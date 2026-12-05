import logging
import sys
from html import escape

from PySide6.QtWidgets import (
    QMainWindow,
    QFrame,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QTabBar,
    QSystemTrayIcon,
    QMenu,
    QApplication,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidgetAction,
)
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, QUrl, QSize, Signal, QTimer
from PySide6.QtGui import QDesktopServices, QIcon, QAction, QPainter, QPainterPath, QPen, QColor, QFont, QPolygonF, QCursor, QPixmap

from ui.theme_manager import ThemeManager
from ui.animations import AnimatedStackedWidget, AnimatedTabBar, ButtonHoverAnimations, animations_enabled
from ui.cursor_spotlight import CursorSpotlight
from ui.desktop_palette import desktop_palette
from ui.profile_thumbnail import profile_thumbnail
from ui.theme_switch import ThemeSwitch, ThemeTransitionOverlay
from ui.icons import ICON_SIZE, icon
from ui.notifications import StatusToast
from ui.pages.controller_emulation import ControllerEmulation
from ui.pages.controllers import ControllersPage
from ui.pages.settings import SettingsPage
from ui.pages.web_remote import WebRemotePage
from ui.pages.hotkey import HotkeyPage
from ui.pages.profiles import ProfilesPage
from core.settings import SettingsManager
from core.profile_manager import ProfileManager

from core.utils.hotkeys import Hotkey
from core.utils.paths import config_path, resource_path
from ui.i18n import apply_translations, tr
from core.version import APP_NAME
from core.vigem import is_vigem_installed
from core.dev_logging import configure_developer_logging

logger = logging.getLogger("vpadconnect.main_window")


class _CircularProfileAvatar(QLabel):
    """Paint profile imagery with a true circular clip and no square widget border."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setScaledContents(False)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        bounds = QRectF(self.rect()).adjusted(0.8, 0.8, -0.8, -0.8)
        clip = QPainterPath()
        clip.addEllipse(bounds)
        painter.setClipPath(clip)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(desktop_palette().inset))
        painter.drawEllipse(bounds)

        pixmap = self.pixmap()
        if pixmap is not None and not pixmap.isNull():
            dpr = max(1.0, pixmap.devicePixelRatioF())
            logical_width = pixmap.width() / dpr
            logical_height = pixmap.height() / dpr
            target_width = min(logical_width, bounds.width())
            target_height = min(logical_height, bounds.height())
            target = QRectF(
                bounds.center().x() - target_width / 2,
                bounds.center().y() - target_height / 2,
                target_width,
                target_height,
            )
            painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))

        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(desktop_palette().control_border), 1.0))
        painter.drawEllipse(bounds)
        painter.end()


class MainWindow(QMainWindow):
    gyro_shortcut_requested = Signal()

    WINDOW_TITLE = APP_NAME
    WINDOW_WIDTH = 1180
    WINDOW_HEIGHT = 760
    MIN_WINDOW_WIDTH = 500
    MIN_WINDOW_HEIGHT = 320
    NAV_PAGE_INDICES = (0, 1, 2, 3, 4)
    IDX_CONTROLLER_EMULATION = 0
    IDX_INPUT_TEST = 1
    IDX_HOTKEY = 2
    IDX_PROFILES = 3

    def __init__(self, app: QApplication) -> None:
        super().__init__()

        # Theme & settings
        self.theme_manager = ThemeManager(app)
        self.media_functions = {
                "volume up": "volume up",
                "volume down": "volume down",
                "play/pause media": "play/pause media",
                "next track": "next track",
                "previous track": "previous track",
                "volume mute": "volume mute",
            }
        self.hotkey = Hotkey(str(config_path("hotkeys.json")))
        self.settings = SettingsManager()
        self.settings.normalize()
        app.setProperty("uiAccent", self.settings.get_ui_accent_color())
        app.setProperty("uiDensity", self.settings.get_ui_density())
        app.setProperty("uiHighContrast", self.settings.get_ui_high_contrast())
        self.theme_manager.apply_theme(self.settings.get_ui_theme())
        configure_developer_logging(self.settings)
        app.setProperty("reducedMotion", self.settings.get_ui_reduced_motion())
        self.profile_manager = ProfileManager(self.settings)
        self.profile_manager.create_default_profile()
        self.vigem_available = is_vigem_installed()
        self._applying_language = False

        # quitting flag
        self._is_quitting = False
        self._tracked_screens = []
        self._screen_signal_connected = False
        self._screen_adjusting = False
        self._native_maximize_leave_tracking = False
        self._preferred_window_size = QSize(self.WINDOW_WIDTH, self.WINDOW_HEIGHT)

        # Keep a compact frameless shell, using Qt's native system move/resize
        # requests so the OS still handles snapping and resize hit-testing.
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle(self.WINDOW_TITLE)
        # Keep the shell usable in compact windows; individual settings pages
        # now scroll independently instead of clipping lower controls.
        self.setMinimumSize(self.MIN_WINDOW_WIDTH, self.MIN_WINDOW_HEIGHT)
        self.resize(self.WINDOW_WIDTH, self.WINDOW_HEIGHT)
        app_icon = QIcon(str(resource_path("ui", "assets", "vpadconnect-icon.ico")))
        self.setWindowIcon(app_icon)
        app.setWindowIcon(app_icon)

        self._shown_tray_hint = False
        for screen in app.screens():
            self._track_screen(screen)
        app.screenAdded.connect(self._track_screen)

        # Main application shell
        central = QWidget(self)
        central.setObjectName("app_root")
        shell_layout = QVBoxLayout(central)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        self.setCentralWidget(central)

        # The caption is separate from app navigation. The unused space remains draggable.
        header = _DraggableTitleBar(self)
        self._title_bar = header
        header.setObjectName("app_header")
        header.setMinimumHeight(56)
        caption_layout = QHBoxLayout(header)
        caption_layout.setContentsMargins(0, 0, 0, 0)
        caption_layout.setSpacing(0)
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(16, 0, 8, 0)
        header_layout.setSpacing(8)
        caption_layout.addLayout(header_layout, 1)

        self._brand_mark = QLabel()
        self._brand_mark.setObjectName("brand_mark")
        self._brand_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._brand_mark.setFixedSize(34, 34)
        self._brand_mark.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        brand_pixmap = app_icon.pixmap(QSize(34, 34), self.devicePixelRatioF())
        if not brand_pixmap.isNull():
            self._brand_mark.setPixmap(brand_pixmap)
        header_layout.addWidget(self._brand_mark)

        brand_title = QLabel("VPadConnect")
        brand_title.setObjectName("brand_title")
        brand_title.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        header_layout.addWidget(brand_title)
        header_layout.addStretch(1)

        self.donate_button = QPushButton("Buy me a coffee")
        self.donate_button.setObjectName("header_donate_button")
        self.donate_button.setIcon(icon("mug-hot", desktop_palette().muted))
        self.donate_button.setIconSize(ICON_SIZE)
        self.donate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.donate_button.setMinimumHeight(38)
        self.donate_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://reymit.ir/arvinnotdev"))
        )
        header_layout.addWidget(
            self.donate_button, 0, Qt.AlignmentFlag.AlignVCenter
        )

        self._avatar_container = QPushButton()
        self._avatar_container.setObjectName("profile_chip")
        self._avatar_container.setFlat(False)
        self._avatar_container.setCursor(Qt.CursorShape.PointingHandCursor)
        self._avatar_container.setFixedWidth(240)
        self._avatar_container.setFixedHeight(46)
        avatar_layout = QHBoxLayout(self._avatar_container)
        avatar_layout.setContentsMargins(12, 6, 12, 6)
        avatar_layout.setSpacing(10)

        self._sidebar_avatar = _CircularProfileAvatar(self._avatar_container)
        self._sidebar_avatar.setObjectName("profile_avatar")
        self._sidebar_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sidebar_avatar.setFixedSize(30, 30)
        self._sidebar_avatar.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        avatar_layout.addWidget(self._sidebar_avatar, alignment=Qt.AlignmentFlag.AlignVCenter)
        profile_copy = QVBoxLayout()
        profile_copy.setContentsMargins(0, 0, 0, 0)
        profile_copy.setSpacing(1)
        self._sidebar_profile_name = QLabel("")
        self._sidebar_profile_name.setObjectName("sidebar_profile_name")
        self._sidebar_profile_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._sidebar_profile_name.setTextFormat(Qt.TextFormat.PlainText)
        self._sidebar_profile_name.setProperty("_i18n_dynamic", True)
        self._sidebar_profile_name.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self._sidebar_profile_label = QLabel("No profile active")
        self._sidebar_profile_label.setObjectName("sidebar_profile_label")
        self._sidebar_profile_label.setProperty("_i18n_dynamic", True)
        self._sidebar_profile_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        profile_copy.addWidget(self._sidebar_profile_name)
        profile_copy.addWidget(self._sidebar_profile_label)
        avatar_layout.addLayout(profile_copy, 1)
        self._profile_dropdown_chevron = QLabel()
        self._profile_dropdown_chevron.setFixedSize(14, 14)
        self._refresh_profile_chevron()
        self._profile_dropdown_chevron.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        avatar_layout.addWidget(self._profile_dropdown_chevron)
        self._profile_selector_menu = QMenu(self)
        self._profile_selector_menu.setObjectName("profile_selector_menu")
        self._profile_selector_menu.setFixedWidth(304)
        self._profile_selector_menu.setToolTipsVisible(True)
        self._profile_selector_menu.aboutToShow.connect(self._refresh_profile_menu)
        self._avatar_container.setMenu(self._profile_selector_menu)

        # A floating theme control stays anchored to the app canvas rather than
        # taking space in the title bar or the navigation row.
        self.theme_switch = ThemeSwitch(
            self.settings.get_ui_theme(),
            self.settings.get_ui_language(),
            central,
        )
        self.theme_switch.clicked.connect(self._toggle_theme)

        # Caption buttons are flush to the top and right, independent of header padding.
        window_controls = QWidget(header)
        window_controls.setFixedHeight(56)
        caption_buttons = QHBoxLayout(window_controls)
        caption_buttons.setContentsMargins(0, 0, 12, 0)
        caption_buttons.setSpacing(0)

        self._window_minimize = _CaptionButton("minimize")
        self._window_minimize.clicked.connect(self.showMinimized)
        self._window_maximize = _CaptionButton("maximize")
        self._window_maximize.clicked.connect(self._toggle_window_maximized)
        self._window_close = _CaptionButton("close")
        self._window_close.clicked.connect(self.close)

        for control in (
            self._window_minimize,
            self._window_maximize,
            self._window_close,
        ):
            caption_buttons.addWidget(control)
        caption_layout.addWidget(
            window_controls, 0,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )

        shell_layout.addWidget(header)
        body = QWidget()
        body.setObjectName("app_body")
        main_layout = QVBoxLayout(body)
        self._main_layout = main_layout
        main_layout.setContentsMargins(20, 13, 20, 17)
        main_layout.setSpacing(11)
        shell_layout.addWidget(body, 1)

        # Keep the original page mapping and support overflow on narrow displays.
        self.menu = AnimatedTabBar()
        self.menu.setObjectName("top_navigation")
        self.menu.setDocumentMode(True)
        self.menu.setDrawBase(False)
        self.menu.setExpanding(False)
        self.menu.setMovable(False)
        self.menu.setUsesScrollButtons(False)
        self.menu.setElideMode(Qt.TextElideMode.ElideNone)
        self.menu.setShape(QTabBar.Shape.RoundedNorth)
        for glyph, label in (
            ("gamepad", "Controller Emulation"),
            ("chart-line", "Input Test"),
            ("keyboard", "Hotkeys"),
            ("id-card", "Profiles"),
            ("sliders", "Settings"),
        ):
            self.menu.addTab(icon(glyph, "#7787a4"), label)
        self.menu.setIconSize(ICON_SIZE)
        self._refresh_nav_icons()
        self.menu.setMinimumHeight(46)
        self.menu.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        navigation_row = QFrame()
        navigation_row.setObjectName("navigation_row")
        navigation_layout = QHBoxLayout(navigation_row)
        navigation_layout.setContentsMargins(0, 0, 0, 0)
        navigation_layout.setSpacing(12)
        navigation_layout.addWidget(self.menu, 1)

        # Keep the active profile horizontally aligned with the navigation tabs.
        self._profile_controls = QWidget(navigation_row)
        self._profile_controls.setObjectName("profile_controls")
        self._profile_controls.setFixedWidth(self._avatar_container.width())
        profile_controls_layout = QHBoxLayout(self._profile_controls)
        profile_controls_layout.setContentsMargins(0, 0, 0, 0)
        profile_controls_layout.setSpacing(0)
        profile_controls_layout.addWidget(self._avatar_container)

        navigation_layout.addWidget(
            self._profile_controls, 0, Qt.AlignmentFlag.AlignVCenter
        )
        main_layout.addWidget(navigation_row)
        self._update_minimum_window_width()

        # Keep the original page mapping; the profile selector remains in the navigation row.
        self.pages = AnimatedStackedWidget()
        self.pages.setObjectName("content_stack")

        controllers_page = ControllersPage(
            self.settings, vigem_available=self.vigem_available
        )
        self.controllers_page = controllers_page
        self._keyboard_module = None
        self._gyro_shortcut_handle = None
        hotkey_page = HotkeyPage(self.hotkey)
        self.hotkey_page = hotkey_page

        self.controller_emulation_page = ControllerEmulation(
            self.settings, controllers_page, hotkey_page,
            vigem_available=self.vigem_available,
            theme_switch=self.theme_switch,
        )
        self.controller_emulation_page.notification_requested.connect(
            self._show_status_notification
        )
        self.controller_emulation_page.vigem_recheck_requested.connect(
            self._refresh_vigem_status
        )
        self.controllers_page.vigem_recheck_requested.connect(
            self._refresh_vigem_status
        )
        self.pages.addWidget(self.controller_emulation_page)

        # Keep Web Companion as an internal service owned by the main window.
        # Pairing is initiated from Controller Emulation, not a separate page.
        self.web_remote_page = WebRemotePage(
            self.settings, controllers_page, hotkey_page,
            status_changed=self._refresh_tray_menu,
            vigem_available=self.vigem_available,
            parent=self,
        )
        self.web_remote_page.vigem_recheck_requested.connect(
            self._refresh_vigem_status
        )
        self.controller_emulation_page.set_web_remote_service(self.web_remote_page)
        self.pages.addWidget(controllers_page)
        self.pages.addWidget(hotkey_page)

        self.profiles_page = ProfilesPage(self.profile_manager, self.settings)
        self.profiles_page.profile_loaded.connect(self._on_profile_loaded)
        self.profiles_page.profile_changed.connect(self._refresh_profile_selector)
        self.pages.addWidget(self.profiles_page)

        self.settings_page = SettingsPage(
            self.theme_manager, self.settings, self.profile_manager, self.hotkey
        )
        self.controller_emulation_page.raw_hid_report.connect(
            self.settings_page.append_raw_hid_report
        )
        self.settings_page.raw_hid_monitor_state_changed.connect(
            self.controller_emulation_page.set_raw_hid_monitor_active
        )
        self.pages.addWidget(self.settings_page)
        self.settings_page.combo_lang.currentIndexChanged.connect(
            lambda _index: self._apply_language()
        )
        self.settings_page.vibration_enabled_changed.connect(
            self.controllers_page.set_vibration_enabled
        )
        self.settings_page.full_reset_completed.connect(
            self._on_full_reset_completed
        )

        self.page_content_frame = QFrame()
        self.page_content_frame.setObjectName("page_content_frame")
        page_content_layout = QVBoxLayout(self.page_content_frame)
        page_content_layout.setContentsMargins(0, 0, 0, 0)
        page_content_layout.setSpacing(0)
        page_content_layout.addWidget(self.pages, 1)
        main_layout.addWidget(self.page_content_frame, 1)

        self._previous_navigation_index = max(0, self.menu.currentIndex())
        self.menu.currentChanged.connect(self._on_menu_index_changed)
        self.menu.setCurrentIndex(self.IDX_CONTROLLER_EMULATION)
        self.pages.setCurrentIndex(0)

        # Initialize sidebar avatar
        self._refresh_profile_selector()
        self._apply_language()

        self.gyro_shortcut_requested.connect(self.controllers_page.toggle_selected_gyro)
        self._register_gyro_shortcut()

        # Restore the ambient desktop effects retained in main: subtle button
        # hover glow and the cursor-following spotlight behind the pointer.
        self._button_hover_animations = ButtonHoverAnimations(self)
        self._cursor_spotlight = CursorSpotlight(central)
        self._theme_transition_overlay = None

        self._status_toast = StatusToast(self)
        for widget in (self, *self.findChildren(QWidget)):
            widget.setMouseTracking(True)
        app.installEventFilter(self)

        # Tray
        self.tray_icon: QSystemTrayIcon | None = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._init_tray_icon()
            app.setQuitOnLastWindowClosed(False)
        app.aboutToQuit.connect(self.shutdown)
        if self.settings.get_auto_start_control_server():
            QTimer.singleShot(0, self.web_remote_page.start_server)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._screen_adjusting and not self.isMaximized():
            self._preferred_window_size = event.size()
        if hasattr(self, "_status_toast"):
            self._status_toast.reposition()
        if hasattr(self, "_main_layout"):
            compact = self.width() < 1000
            self._main_layout.setContentsMargins(
                10 if compact else 18,
                6 if compact else 9,
                10 if compact else 18,
                8 if compact else 14,
            )
            self._main_layout.setSpacing(6 if compact else 9)
        self._update_minimum_window_width()

    def _update_minimum_window_width(self) -> None:
        """Keep navigation responsive without blocking Windows Snap zones."""
        menu = getattr(self, "menu", None)
        profile_controls = getattr(self, "_profile_controls", None)
        avatar = getattr(self, "_avatar_container", None)
        if menu is None or profile_controls is None or avatar is None:
            return

        compact_navigation = self.width() < 1000
        target_profile_width = 152 if compact_navigation else 240
        if avatar.width() != target_profile_width:
            avatar.setFixedWidth(target_profile_width)
            profile_controls.setFixedWidth(target_profile_width)

        if menu.property("compact") != compact_navigation:
            menu.setProperty("compact", compact_navigation)
            menu.style().unpolish(menu)
            menu.style().polish(menu)
            menu.updateGeometry()
            # Recalculate after Qt has rebuilt the tab geometries for the
            # compact stylesheet; the current tabRect values can still be stale.
            QTimer.singleShot(0, self._update_minimum_window_width)

        menu.setMinimumWidth(0)
        menu.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        menu.setElideMode(
            Qt.TextElideMode.ElideRight
            if compact_navigation else Qt.TextElideMode.ElideNone
        )
    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._update_minimum_window_width()
        self._apply_native_window_chrome()
        handle = self.windowHandle()
        if handle is not None:
            if not self._screen_signal_connected:
                handle.screenChanged.connect(self._on_screen_changed)
                self._screen_signal_connected = True
            self._on_screen_changed(handle.screen() or self.screen())

    def _native_caption_hit_test(self, global_position: QPoint) -> int | None:
        """Return Win32 hit-test codes for the custom caption and its buttons."""
        def widget_rect(widget):
            if widget is None:
                return None
            try:
                return QRect(widget.mapToGlobal(QPoint(0, 0)), widget.size())
            except RuntimeError:
                return None

        maximize_rect = widget_rect(getattr(self, "_window_maximize", None))
        if maximize_rect is not None and maximize_rect.contains(global_position):
            return 9  # HTMAXBUTTON: enable the Windows 11 Snap Layout flyout.

        for widget in (
            getattr(self, "_window_minimize", None),
            getattr(self, "_window_close", None),
            getattr(self, "donate_button", None),
            getattr(self, "_avatar_container", None),
        ):
            rect = widget_rect(widget)
            if rect is not None and rect.contains(global_position):
                return 1  # HTCLIENT: keep custom child controls interactive.

        title_bar_rect = widget_rect(getattr(self, "_title_bar", None))
        if title_bar_rect is not None and title_bar_rect.contains(global_position):
            return 2  # HTCAPTION: let Windows perform native move/snap handling.
        return None

    def _set_native_maximize_hover(self, hovered: bool) -> None:
        button = getattr(self, "_window_maximize", None)
        if button is not None:
            button.set_native_hover(hovered)

    def _track_native_nonclient_leave(self) -> None:
        """Request WM_NCMOUSELEAVE so native caption hover can be cleared reliably."""
        if self._native_maximize_leave_tracking:
            return

        try:
            import ctypes
            from ctypes import wintypes

            class _TrackMouseEvent(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD),
                    ("hwndTrack", wintypes.HWND),
                    ("dwHoverTime", wintypes.DWORD),
                ]

            tracking = _TrackMouseEvent()
            tracking.cbSize = ctypes.sizeof(_TrackMouseEvent)
            tracking.dwFlags = 0x00000002 | 0x00000010  # TME_LEAVE | TME_NONCLIENT
            tracking.hwndTrack = wintypes.HWND(int(self.winId()))
            tracking.dwHoverTime = 0

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            track_mouse_event = user32.TrackMouseEvent
            track_mouse_event.argtypes = [ctypes.POINTER(_TrackMouseEvent)]
            track_mouse_event.restype = wintypes.BOOL
            self._native_maximize_leave_tracking = bool(
                track_mouse_event(ctypes.byref(tracking))
            )
            if not self._native_maximize_leave_tracking:
                logger.debug(
                    "Could not track native caption mouse leave: %s",
                    ctypes.get_last_error(),
                )
        except (AttributeError, OSError, TypeError, ValueError, ctypes.ArgumentError):
            self._native_maximize_leave_tracking = False
            logger.debug("Native caption hover tracking is unavailable", exc_info=True)

    def nativeEvent(self, event_type, message):
        """Expose native Snap handling and mirror non-client hover into the Qt button."""
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                class _NativeMessage(ctypes.Structure):
                    _fields_ = [
                        ("hwnd", wintypes.HWND),
                        ("message", wintypes.UINT),
                        ("wParam", wintypes.WPARAM),
                        ("lParam", wintypes.LPARAM),
                        ("time", wintypes.DWORD),
                        ("pt", wintypes.POINT),
                    ]

                native_message = ctypes.cast(
                    int(message), ctypes.POINTER(_NativeMessage)
                ).contents
                message_id = int(native_message.message)
                if message_id == 0x00A0:  # WM_NCMOUSEMOVE
                    is_maximize_button = int(native_message.wParam) == 9  # HTMAXBUTTON
                    self._set_native_maximize_hover(is_maximize_button)
                    if is_maximize_button:
                        self._track_native_nonclient_leave()
                elif message_id == 0x02A2:  # WM_NCMOUSELEAVE
                    self._native_maximize_leave_tracking = False
                    self._set_native_maximize_hover(False)
                elif message_id == 0x0084:  # WM_NCHITTEST
                    packed = int(native_message.lParam)
                    point = QPoint(
                        ctypes.c_short(packed & 0xFFFF).value,
                        ctypes.c_short((packed >> 16) & 0xFFFF).value,
                    )
                    hit_code = self._native_caption_hit_test(point)
                    if hit_code is not None:
                        return True, hit_code
            except (AttributeError, OSError, TypeError, ValueError, ctypes.ArgumentError):
                logger.debug("Native caption hit-testing is unavailable", exc_info=True)

        return super().nativeEvent(event_type, message)

    def _enable_windows_snap_styles(self) -> None:
        """Keep native resize/maximize styles while retaining the frameless UI."""
        if sys.platform != "win32":
            return

        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        get_style = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_style = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_style.argtypes = [wintypes.HWND, ctypes.c_int]
        get_style.restype = ctypes.c_ssize_t
        set_style.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        set_style.restype = ctypes.c_ssize_t

        hwnd = wintypes.HWND(int(self.winId()))
        current_style = int(get_style(hwnd, -16))  # GWL_STYLE
        required_styles = (
            0x00040000  # WS_THICKFRAME: resizable window frame
            | 0x00010000  # WS_MAXIMIZEBOX
            | 0x00020000  # WS_MINIMIZEBOX
            | 0x00080000  # WS_SYSMENU
        )
        updated_style = current_style | required_styles
        if updated_style == current_style:
            return

        set_style(hwnd, -16, updated_style)
        user32.SetWindowPos.argtypes = [
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        flags = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
        if not user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, flags):
            raise ctypes.WinError(ctypes.get_last_error())

    def _apply_native_window_chrome(self) -> None:
        """Request rounded Windows corners and a theme-matched native border."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            self._enable_windows_snap_styles()
            dwmapi = ctypes.WinDLL("dwmapi")
            dwmapi.DwmSetWindowAttribute.argtypes = [
                wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
            ]
            dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
            hwnd = wintypes.HWND(int(self.winId()))

            # DWMWA_WINDOW_CORNER_PREFERENCE / DWMWCP_ROUND (Windows 11).
            corner_preference = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(
                hwnd, 33, ctypes.byref(corner_preference),
                ctypes.sizeof(corner_preference),
            )

            theme = self.settings.get_ui_theme()
            border_hex = desktop_palette(theme).control_border
            red = int(border_hex[1:3], 16)
            green = int(border_hex[3:5], 16)
            blue = int(border_hex[5:7], 16)
            # DWM expects COLORREF (0x00BBGGRR).
            border_color = ctypes.c_uint(red | (green << 8) | (blue << 16))
            dwmapi.DwmSetWindowAttribute(
                hwnd, 34, ctypes.byref(border_color), ctypes.sizeof(border_color)
            )

            dark_mode = ctypes.c_int(1 if theme == "dark" else 0)
            dwmapi.DwmSetWindowAttribute(
                hwnd, 20, ctypes.byref(dark_mode), ctypes.sizeof(dark_mode)
            )
        except (AttributeError, OSError, TypeError, ValueError):
            # Older Windows builds may not expose every DWM attribute.
            logger.debug("Native Windows window styling is unavailable", exc_info=True)

    def apply_theme(self, theme_name: str) -> None:
        if not hasattr(self, "donate_button"):
            return
        self.donate_button.setIcon(icon("mug-hot", desktop_palette(theme_name).muted))
        self._refresh_profile_chevron()
        self._refresh_nav_icons()
        status_toast = getattr(self, "_status_toast", None)
        if status_toast is not None:
            status_toast.apply_theme(theme_name)
            status_toast.reposition()
        if self.isVisible():
            self._apply_native_window_chrome()

    def _toggle_theme(self) -> None:
        theme = "light" if self.theme_manager.current_theme == "dark" else "dark"
        central = self.centralWidget()
        snapshot = None
        origin = None

        # Finish a previous reveal before taking a fresh frame.
        active = self._theme_transition_overlay
        if active is not None:
            active.cancel()
            self._theme_transition_overlay = None

        if central is not None and animations_enabled():
            if hasattr(self, "_cursor_spotlight"):
                self._cursor_spotlight.hide_spotlight()
            snapshot = central.grab()
            origin = self.theme_switch.mapTo(
                central, self.theme_switch.rect().center()
            )

        self.settings_page.set_theme_from_header(theme)

        if snapshot is not None and not snapshot.isNull() and central is not None:
            overlay = ThemeTransitionOverlay(central, snapshot, origin)
            self._theme_transition_overlay = overlay
            overlay.finished.connect(
                lambda current=overlay: self._clear_theme_transition(current)
            )
            overlay.start()

    def _clear_theme_transition(self, overlay) -> None:
        if self._theme_transition_overlay is overlay:
            self._theme_transition_overlay = None

    def hideEvent(self, event) -> None:
        if hasattr(self, "_cursor_spotlight"):
            self._cursor_spotlight.hide_spotlight()
        super().hideEvent(event)

    def _show_status_notification(
        self, title: str, message: str, kind: str = "success"
    ) -> None:
        payload = StatusToast.normalize_payload(title, message, kind)
        if payload is None:
            return
        title, message, kind = payload

        if (not self.isVisible() or self.isMinimized()) and self.tray_icon is not None:
            self.tray_icon.showMessage(
                title,
                message,
                QSystemTrayIcon.MessageIcon.Information,
                StatusToast.DISPLAY_MS,
            )
            return
        self._status_toast.notify(title, message, kind)

    def eventFilter(self, watched, event):
        if isinstance(watched, QWidget) and self._widget_is_in_window(watched):
            if event.type() == QEvent.Type.Show:
                watched.setMouseTracking(True)
            elif event.type() == QEvent.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton and not self.isMaximized():
                    edges = self._window_resize_edges(event.globalPosition().toPoint(), watched)
                    handle = self.windowHandle()
                    if edges and handle is not None and handle.startSystemResize(edges):
                        event.accept()
                        return True
            elif event.type() == QEvent.Type.WindowDeactivate:
                self._native_maximize_leave_tracking = False
                self._set_native_maximize_hover(False)
            elif event.type() == QEvent.Type.MouseMove:
                global_position = event.globalPosition().toPoint()
                if not self.isMaximized() and not event.buttons():
                    edges = self._window_resize_edges(global_position, watched)
                    cursor = self._resize_cursor_for_edges(edges)
                    if cursor is not None:
                        self.setCursor(cursor)
                    else:
                        self.unsetCursor()

                central = self.centralWidget()
                if central is not None and hasattr(self, "_cursor_spotlight"):
                    local_position = central.mapFromGlobal(global_position)
                    if central.rect().contains(local_position):
                        self._cursor_spotlight.set_target(local_position)
                    else:
                        self._cursor_spotlight.hide_spotlight()
            elif event.type() == QEvent.Type.Leave:
                central = self.centralWidget()
                if central is not None and hasattr(self, "_cursor_spotlight"):
                    local_position = central.mapFromGlobal(QCursor.pos())
                    if not central.rect().contains(local_position):
                        self._cursor_spotlight.hide_spotlight()
        return super().eventFilter(watched, event)

    def _window_resize_edges(self, position, target=None):
        """Return resize edges without intercepting the edge-aligned caption buttons."""
        if target is not None and target.property("captionButton"):
            return Qt.Edges()
        frame = self.frameGeometry()
        margin = 8
        edges = Qt.Edges()
        left = abs(position.x() - frame.left()) <= margin
        right = abs(frame.right() - position.x()) <= margin
        top = abs(position.y() - frame.top()) <= margin
        bottom = abs(frame.bottom() - position.y()) <= margin

        if left:
            edges |= Qt.Edge.LeftEdge
        elif right:
            edges |= Qt.Edge.RightEdge
        if top:
            edges |= Qt.Edge.TopEdge
        elif bottom:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _resize_cursor_for_edges(edges):
        if not edges:
            return None
        left = bool(edges & Qt.Edge.LeftEdge)
        right = bool(edges & Qt.Edge.RightEdge)
        top = bool(edges & Qt.Edge.TopEdge)
        bottom = bool(edges & Qt.Edge.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        return Qt.CursorShape.SizeVerCursor

    def _widget_is_in_window(self, widget) -> bool:
        current = widget
        while isinstance(current, QWidget):
            if current is self:
                return True
            if current.isWindow():
                return False  # Do not intercept pointer events in owned dialogs and menus.
            current = current.parentWidget()
        return False

    def _track_screen(self, screen) -> None:
        if screen is None or screen in self._tracked_screens:
            return
        self._tracked_screens.append(screen)
        screen.availableGeometryChanged.connect(self._on_screen_metrics_changed)
        screen.logicalDotsPerInchChanged.connect(self._on_screen_metrics_changed)

    def _on_screen_metrics_changed(self, *_args) -> None:
        handle = self.windowHandle()
        screen = handle.screen() if handle is not None else self.screen()
        self._on_screen_changed(screen)

    def _on_screen_changed(self, screen) -> None:
        if screen is None:
            return
        self._track_screen(screen)
        available = screen.availableGeometry()
        self.setMinimumSize(
            min(self.MIN_WINDOW_WIDTH, max(1, available.width())),
            min(self.MIN_WINDOW_HEIGHT, max(1, available.height())),
        )
        if self.isMaximized():
            return

        target_size = QSize(
            min(self._preferred_window_size.width(), available.width()),
            min(self._preferred_window_size.height(), available.height()),
        )
        if self.size() != target_size:
            self._screen_adjusting = True
            self.resize(target_size)
            self._screen_adjusting = False

        # Use Qt's logical desktop coordinates so mixed-DPI screens need no
        # physical-pixel conversions. Keep the title bar reachable if a
        # display is removed or its work area changes.
        frame = self.frameGeometry()
        visible_width = min(160, max(1, frame.width()))
        min_x = available.left() - frame.width() + visible_width
        max_x = available.right() - visible_width + 1
        max_y = max(available.top(), available.bottom() - 52 + 1)
        x = min(max(frame.left(), min_x), max_x)
        y = min(max(frame.top(), available.top()), max_y)
        if x != frame.left() or y != frame.top():
            self.move(x, y)

    # --------------------
    # ViGEmBus prerequisite
    # --------------------

    def _refresh_vigem_status(self) -> None:
        """Refresh all UI gates after the user installs the optional driver."""
        available = is_vigem_installed()
        self.vigem_available = available
        self.controller_emulation_page.set_vigem_available(available)
        self.controllers_page.set_vigem_available(available)
        self.web_remote_page.set_vigem_available(available)
        self._refresh_tray_menu()

    def _register_gyro_shortcut(self) -> None:
        """Install the global Ctrl+Shift+G toggle for the selected DualSense."""
        try:
            import keyboard

            self._keyboard_module = keyboard
            self._gyro_shortcut_handle = keyboard.add_hotkey(
                "ctrl+shift+g",
                self.gyro_shortcut_requested.emit,
                suppress=False,
                trigger_on_release=True,
            )
            self.controllers_page.set_gyro_shortcut_available(True)
        except Exception as exc:
            self.controllers_page.set_gyro_shortcut_available(False)
            logger.warning("Could not register Ctrl+Shift+G gyro shortcut: %s", exc)

    # --------------------
    # Menu
    # --------------------

    def _refresh_nav_icons(self) -> None:
        colors = desktop_palette()
        for index, glyph in enumerate(("gamepad", "chart-line", "keyboard", "id-card", "sliders")):
            tint = colors.accent_text if index == self.menu.currentIndex() else colors.muted
            self.menu.setTabIcon(index, icon(glyph, tint))

    def _on_menu_index_changed(self, index: int) -> None:
        if 0 <= index < len(self.NAV_PAGE_INDICES):
            self.pages.setCurrentIndex(self.NAV_PAGE_INDICES[index])
            self._refresh_nav_icons()

    def _sync_caption_controls(self) -> None:
        if not hasattr(self, "_window_close"):
            return
        language = self.settings.get_ui_language()
        self._window_maximize.glyph = "restore" if self.isMaximized() else "maximize"
        for button, label in (
            (self._window_minimize, "Minimize"),
            (self._window_maximize, "Restore" if self.isMaximized() else "Maximize"),
            (self._window_close, "Close"),
        ):
            button.setToolTip(tr(label, language))
            button.setAccessibleName(tr(label, language))
            button.update()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.unsetCursor()
            self._sync_caption_controls()
        elif event.type() == QEvent.Type.DevicePixelRatioChange and hasattr(self, "_sidebar_avatar"):
            self._refresh_profile_selector()

    def _toggle_window_maximized(self) -> None:
        if self.isMaximized():
            self.showNormal()
            handle = self.windowHandle()
            self._on_screen_changed(handle.screen() if handle is not None else self.screen())
        else:
            self.showMaximized()

    # --------------------
    # Tray
    # --------------------

    @staticmethod
    def _create_compact_tray_icon(source_icon: QIcon) -> QIcon:
        """Build padded multi-size variants so the notification-area mark stays restrained."""
        compact = QIcon()
        for size in (16, 20, 24, 32, 40, 48, 64):
            canvas = QPixmap(size, size)
            canvas.fill(Qt.GlobalColor.transparent)
            source = source_icon.pixmap(QSize(size, size))
            if source.isNull():
                continue
            artwork_size = max(10, round(size * 0.76))
            artwork = source.scaled(
                artwork_size,
                artwork_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            painter = QPainter(canvas)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawPixmap(
                (size - artwork.width()) // 2,
                (size - artwork.height()) // 2,
                artwork,
            )
            painter.end()
            compact.addPixmap(canvas)
        return compact if not compact.isNull() else source_icon

    def _init_tray_icon(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray_icon = QSystemTrayIcon(self)
        app_icon = QIcon(str(resource_path("ui", "assets", "vpadconnect-icon.ico")))
        if app_icon.isNull():
            app_icon = QIcon.fromTheme("applications-system")
        if app_icon.isNull():
            app_icon = icon("gamepad", desktop_palette().muted)
        tray_icon.setIcon(self._create_compact_tray_icon(app_icon))
        tray_icon.setToolTip(self.WINDOW_TITLE)
        self.tray_icon = tray_icon
        self._create_tray_menu()
        tray_icon.activated.connect(self._on_tray_activated)
        tray_icon.show()
        app = QApplication.instance()
        if app is not None:
            app.setQuitOnLastWindowClosed(False)

    def _create_tray_menu(self) -> None:
        if self.tray_icon is None:
            return
        menu = QMenu(self)
        menu.setObjectName("tray_context_menu")
        self._tray_menu = menu
        self._tray_status_action = QAction("Web Companion: stopped", menu)
        self._tray_status_action.setIcon(icon("circle-info", desktop_palette().muted))
        self._tray_status_action.setEnabled(False)
        menu.addAction(self._tray_status_action)
        self._tray_status_separator = menu.addSeparator()

        self._tray_show_action = QAction("Show window", menu)
        self._tray_show_action.setIcon(icon("window-maximize", desktop_palette().accent_text))
        self._tray_show_action.triggered.connect(self._show_from_tray)
        menu.addAction(self._tray_show_action)
        self._tray_hide_action = QAction("Hide window", menu)
        self._tray_hide_action.setIcon(icon("window-minimize", desktop_palette().muted))
        self._tray_hide_action.triggered.connect(self.hide)
        menu.addAction(self._tray_hide_action)
        menu.addSeparator()
        self._tray_nav_actions = []
        for label, index, glyph in (
            ("Controllers", self.IDX_CONTROLLER_EMULATION, "gamepad"),
            ("Hotkeys", self.IDX_HOTKEY, "keyboard"),
            ("Input Test", self.IDX_INPUT_TEST, "chart-line"),
        ):
            action = QAction(label, menu)
            action.setIcon(icon(glyph, desktop_palette().muted))
            action.triggered.connect(
                lambda checked=False, target=index: self._show_page_from_tray(target)
            )
            menu.addAction(action)
            self._tray_nav_actions.append((action, glyph))

        menu.addSeparator()
        quit_action = QAction("Quit", menu)
        quit_action.setIcon(icon("power-off", desktop_palette().danger))
        self._tray_quit_action = quit_action
        quit_action.triggered.connect(self._quit_from_tray)
        menu.addAction(quit_action)
        menu.aboutToShow.connect(self._refresh_tray_menu)
        self.tray_icon.setContextMenu(menu)
        self._refresh_tray_menu()

    def _refresh_tray_menu(self) -> None:
        if self.tray_icon is None:
            return
        web_server = getattr(getattr(self, "web_remote_page", None), "web_server", None)
        web_count = max(0, int(web_server.client_count)) if web_server else 0
        controller_count = len(
            getattr(self.controller_emulation_page, "mappers", {})
        )
        palette = desktop_palette()
        self._tray_status_action.setIcon(icon("gamepad", palette.muted))
        self._tray_show_action.setIcon(icon("window-maximize", palette.accent_text))
        self._tray_hide_action.setIcon(icon("window-minimize", palette.muted))
        for action, glyph in getattr(self, "_tray_nav_actions", []):
            action.setIcon(icon(glyph, palette.muted))
        if hasattr(self, "_tray_quit_action"):
            self._tray_quit_action.setIcon(icon("power-off", palette.danger))

        language = self.settings.get_ui_language()
        summary_counts = []
        tooltip_counts = []
        if controller_count:
            controller_label = tr("Controllers", language)
            summary_counts.append(f"{controller_count} {controller_label}")
            tooltip_counts.append(f"{controller_count} {controller_label}")
        if web_count:
            summary_counts.append(f"{web_count} Web")
            tooltip_counts.append(
                f"{web_count} {tr('Web Companion', language)}"
            )

        has_connections = bool(summary_counts)
        self._tray_status_action.setText(" · ".join(summary_counts))
        self._tray_status_action.setVisible(has_connections)
        self._tray_status_separator.setVisible(has_connections)

        tooltip = self.WINDOW_TITLE
        if tooltip_counts:
            tooltip = f"{tooltip} — " + " · ".join(tooltip_counts)
        self.tray_icon.setToolTip(tooltip)
        self._tray_hide_action.setEnabled(self.isVisible())

    def _on_profile_loaded(self, profile_name: str) -> None:
        """Called when a profile is activated from the Profiles page."""
        self._refresh_profile_selector()
        self.controller_emulation_page.reload_controller_layouts()
        self.settings_page.reload_from_settings()
        self._apply_language()
        # Reload theme in case it changed
        try:
            theme = self.settings.get_ui_theme()
            self.theme_manager.apply_theme(theme)
            self._apply_native_window_chrome()
        except Exception:
            pass

    def _on_full_reset_completed(self) -> None:
        """Refresh active UI/services after SettingsPage restores factory defaults."""
        try:
            self.hotkey.update_hotkeys(force=True)
            self.hotkey_page.refresh_list()
            self.profiles_page.refresh_list()
            self.controller_emulation_page.reload_controller_layouts()
            self.controllers_page.set_vibration_enabled(
                self.settings.get_vibration_enabled()
            )
            self.controllers_page.refresh_controller_settings()
        except Exception:
            logger.exception(
                "Could not fully refresh controller UI after settings reset"
            )

        try:
            server = getattr(self.web_remote_page, "web_server", None)
            if server is not None:
                server.reset_session_permissions()
        except Exception:
            logger.exception(
                "Could not refresh active remote permissions after settings reset"
            )

        self.settings_page.reload_from_settings()
        try:
            self.theme_manager.apply_theme(self.settings.get_ui_theme())
            self._apply_native_window_chrome()
        except Exception:
            logger.exception("Could not apply factory theme after settings reset")
        self._apply_language()
        self._refresh_profile_selector()
        self._refresh_tray_menu()

    def _refresh_profile_chevron(self) -> None:
        glyph = icon("chevron-down", desktop_palette().muted)
        self._profile_dropdown_chevron.setPixmap(glyph.pixmap(QSize(12, 12), self.devicePixelRatioF()))
        self._profile_dropdown_chevron.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def _refresh_profile_selector(self) -> None:
        """Update the profile chip; the popup is populated on demand."""
        name = self.profile_manager.get_active_profile_name()
        language = self.settings.get_ui_language()
        image_path = self.profile_manager.get_profile_image_path(name) if name else None
        thumbnail = profile_thumbnail(image_path, 30, self.devicePixelRatioF())
        if thumbnail.isNull():
            placeholder = icon("user", desktop_palette().accent_text)
            self._sidebar_avatar.setPixmap(
                placeholder.pixmap(QSize(18, 18), self.devicePixelRatioF())
            )
        else:
            self._sidebar_avatar.setPixmap(thumbnail)
        self._sidebar_avatar.setVisible(True)
        available = 154
        title = name or tr("Profiles", language)
        self._sidebar_profile_name.setText(self._sidebar_profile_name.fontMetrics().elidedText(
            title, Qt.TextElideMode.ElideRight, available,
        ))
        self._sidebar_profile_label.setText(tr("Active profile" if name else "No profile active", language))
        label = tr("Switch active profile", language)
        description = f"{label}: {name}" if name else label
        self._avatar_container.setToolTip(f"<qt>{escape(description)}</qt>")
        self._avatar_container.setAccessibleName(description)

    def _add_profile_menu_widget(self, widget: QWidget) -> None:
        action = QWidgetAction(self._profile_selector_menu)
        action.setDefaultWidget(widget)
        self._profile_selector_menu.addAction(action)

    def _refresh_profile_menu(self) -> None:
        menu = getattr(self, "_profile_selector_menu", None)
        if menu is None:
            return

        menu.clear()
        language = self.settings.get_ui_language()
        active_name = self.profile_manager.get_active_profile_name()
        profiles = [
            profile for profile in self.profile_manager.list_profiles()
            if profile.get("name")
        ]

        header = QFrame(menu)
        header.setObjectName("profileMenuHeader")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(10, 7, 10, 9)
        header_layout.setSpacing(3)
        heading = QLabel(tr("Your Profiles", language), header)
        heading.setObjectName("profileMenuHeading")
        subtitle = QLabel(
            tr("Manage your application settings profiles", language), header
        )
        subtitle.setObjectName("profileMenuSubtitle")
        subtitle.setWordWrap(True)
        header_layout.addWidget(heading)
        header_layout.addWidget(subtitle)
        self._add_profile_menu_widget(header)
        menu.addSeparator()

        if not profiles:
            empty = QLabel(tr("No profile active", language), menu)
            empty.setObjectName("profileMenuEmpty")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setMinimumHeight(48)
            self._add_profile_menu_widget(empty)
        else:
            for profile in profiles:
                name = str(profile["name"])
                is_active = name == active_name
                row = QPushButton(menu)
                row.setObjectName("profileMenuItem")
                row.setProperty("active", is_active)
                row.setCursor(Qt.CursorShape.PointingHandCursor)
                row.setFlat(True)
                row.setMinimumHeight(54)
                row.setAccessibleName(
                    f"{name} — {tr('Active profile', language)}"
                    if is_active else name
                )
                row.setToolTip(name)
                row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(8, 5, 9, 5)
                row_layout.setSpacing(10)

                avatar = _CircularProfileAvatar(row)
                avatar.setObjectName("profileMenuAvatar")
                avatar.setFixedSize(34, 34)
                thumbnail = profile_thumbnail(
                    self.profile_manager.get_profile_image_path(name),
                    34,
                    self.devicePixelRatioF(),
                )
                if thumbnail.isNull():
                    placeholder = icon("user", desktop_palette().accent_text)
                    avatar.setPixmap(
                        placeholder.pixmap(QSize(18, 18), self.devicePixelRatioF())
                    )
                else:
                    avatar.setPixmap(thumbnail)
                avatar.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
                )
                row_layout.addWidget(avatar)

                name_label = QLabel(name, row)
                name_label.setObjectName("profileMenuName")
                name_label.setTextFormat(Qt.TextFormat.PlainText)
                name_label.setSizePolicy(
                    QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
                )
                name_label.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
                )
                available_width = 155 if is_active else 215
                name_label.setText(
                    name_label.fontMetrics().elidedText(
                        name, Qt.TextElideMode.ElideRight, available_width
                    )
                )
                row_layout.addWidget(name_label, 1)

                if is_active:
                    badge = QLabel(tr("Active", language), row)
                    badge.setObjectName("profileMenuBadge")
                    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    badge.setAttribute(
                        Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
                    )
                    row_layout.addWidget(badge)

                row.clicked.connect(
                    lambda checked=False, selected=name: self._select_profile_from_menu(selected)
                )
                self._add_profile_menu_widget(row)

        menu.addSeparator()
        footer = QPushButton(menu)
        footer.setObjectName("profileMenuManage")
        footer.setCursor(Qt.CursorShape.PointingHandCursor)
        footer.setFlat(True)
        footer.setMinimumHeight(38)
        footer.setIcon(icon("id-card", desktop_palette().accent_text))
        footer.setIconSize(QSize(14, 14))
        footer.setText(tr("Profiles", language))
        footer.clicked.connect(self._open_profiles_from_menu)
        self._add_profile_menu_widget(footer)

    def _select_profile_from_menu(self, name: str) -> None:
        self._profile_selector_menu.hide()
        self._switch_profile(name)

    def _open_profiles_from_menu(self) -> None:
        self._profile_selector_menu.hide()
        self.menu.setCurrentIndex(self.IDX_PROFILES)

    def _switch_profile(self, name: str) -> None:
        """Activate a profile selected from the title-bar dropdown."""
        if name == self.profile_manager.get_active_profile_name():
            return
        if self.profile_manager.activate_profile(name):
            self.profiles_page.refresh_list()
            self._on_profile_loaded(name)

    def _apply_language(self) -> None:
        """Apply the selected UI language without changing layout direction."""
        if self._applying_language:
            return
        self._applying_language = True
        try:
            language = self.settings_page.combo_lang.currentData()
            if language not in ("eng", "fa", "es"):
                language = self.settings.get_ui_language()
            self.settings.set_ui_language(language or "eng")
            self.settings.save()
        except Exception:
            language = "eng"
        try:
            apply_translations(self, language)
            self.controller_emulation_page.hidhide_card.apply_language(language)
            self.controllers_page.apply_language(language)
            self.hotkey_page.apply_language(language)
            self.profiles_page.apply_language()
            self.web_remote_page.apply_language(language)
            self.theme_switch.set_language(language)
            self._refresh_profile_selector()
            self._sync_caption_controls()
            self.menu.updateGeometry()
            self._update_minimum_window_width()
            QTimer.singleShot(0, self._update_minimum_window_width)
        finally:
            self._applying_language = False

    def _show_page_from_tray(self, index: int) -> None:
        self.menu.setCurrentIndex(index)
        self._show_from_tray()

    def _quit_from_tray(self) -> None:
        self._is_quitting = True
        QApplication.quit()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:

        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):

            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self._show_from_tray()

    def _show_from_tray(self) -> None:

        self.show()

        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowMinimized)

        self.activateWindow()
        self.raise_()
        self._refresh_tray_menu()

    def shutdown(self) -> None:
        if getattr(self, "_shutdown_complete", False):
            return
        self._shutdown_complete = True
        if self._keyboard_module is not None and self._gyro_shortcut_handle is not None:
            try:
                self._keyboard_module.remove_hotkey(self._gyro_shortcut_handle)
            except Exception:
                logger.debug("Could not unregister gyro keyboard shortcut", exc_info=True)
            self._gyro_shortcut_handle = None
        try:
            self.web_remote_page.shutdown()
        except Exception as exc:
            logger.exception("Web Companion shutdown failed")
        try:
            self.controller_emulation_page.shutdown()
        except Exception as exc:
            logger.exception("HID shutdown failed")
        try:
            self.controllers_page.refresh_timer.stop()
        except Exception:
            pass
        if self.tray_icon is not None:
            self.tray_icon.hide()

    # --------------------
    # Close behavior
    # --------------------

    def closeEvent(self, event) -> None:
        # If we are quitting explicitly (from menu or tray), exit
        if self._is_quitting:
            self.shutdown()
            event.accept()
            return

        # Otherwise, go to tray (if available)
        if self.tray_icon is not None:

            self.hide()

            if not self._shown_tray_hint:
                try:
                    self.tray_icon.showMessage(
                        self.WINDOW_TITLE,
                        "Application is still running in the tray. "
                        "Use the tray icon to restore or quit.",
                    )
                except Exception:
                    pass

                self._shown_tray_hint = True

            event.ignore()
        else:
            self.shutdown()
            super().closeEvent(event)


# ------------------------------------------------------------------
# In-app draggable header behavior
# ------------------------------------------------------------------

class _DraggableTitleBar(QWidget):
    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window
        self._press_position = None
        self._drag_offset = None
        self._native_move_started = False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_position = event.globalPosition().toPoint()
            self._drag_offset = self._press_position - self._window.frameGeometry().topLeft()
            self._native_move_started = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._native_move_started:
            event.accept()
            return
        if self._press_position is not None and event.buttons() & Qt.MouseButton.LeftButton:
            cursor_position = event.globalPosition().toPoint()
            if (cursor_position - self._press_position).manhattanLength() < QApplication.startDragDistance():
                event.accept()
                return
            handle = self._window.windowHandle()
            self._press_position = None
            if handle is not None and handle.startSystemMove():
                self._native_move_started = True
                event.accept()
                return
        if self._drag_offset is not None and not self._window.isMaximized() and event.buttons() & Qt.MouseButton.LeftButton:
            cursor_position = event.globalPosition().toPoint()
            target_position = cursor_position - self._drag_offset

            # Keep the draggable title bar inside the monitor's work area.
            # availableGeometry excludes the taskbar/dock, so the controls
            # remain reachable even when the user drags the window downward.
            screen = QApplication.screenAt(cursor_position) or self._window.screen()
            if screen is not None:
                available = screen.availableGeometry()
                frame = self._window.frameGeometry()
                titlebar_height = max(self.height(), 52)
                min_y = available.top()
                max_y = max(min_y, available.bottom() - titlebar_height + 1)
                target_position.setY(
                    min(max(target_position.y(), min_y), max_y)
                )

                # Keep a useful part of the title bar reachable horizontally.
                visible_width = min(160, max(1, self.width()))
                min_x = available.left() - frame.width() + visible_width
                max_x = available.right() - visible_width + 1
                target_position.setX(
                    min(max(target_position.x(), min_x), max_x)
                )

            self._window.move(target_position)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._press_position = None
        self._drag_offset = None
        self._native_move_started = False
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_position = self._drag_offset = None
            self._window._toggle_window_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _CaptionButton(QPushButton):
    """Caption control with Qt hover plus native Windows non-client hover support."""

    def __init__(self, glyph: str):
        super().__init__()
        self.glyph = glyph
        self._native_hover = False
        self.setObjectName(f"window_{glyph}")
        self.setProperty("captionButton", True)
        self.setFixedSize(44, 42)

    def set_native_hover(self, hovered: bool) -> None:
        hovered = bool(hovered)
        if self._native_hover == hovered:
            return
        self._native_hover = hovered
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        colors = desktop_palette()
        high_contrast = self.glyph == "close" and (self.underMouse() or self.isDown())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if (
            self.glyph in {"maximize", "restore"}
            and self._native_hover
            and not self.underMouse()
        ):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors.hover))
            painter.drawRect(self.rect())
        painter.setPen(QPen(QColor("white" if high_contrast else colors.text), 1.35))
        painter.translate(self.width() / 2, self.height() / 2)
        if self.glyph == "minimize":
            painter.drawLine(QPointF(-6, 2), QPointF(6, 2))
        elif self.glyph == "maximize":
            painter.drawRect(QRectF(-5.5, -5.5, 11, 11))
        elif self.glyph == "restore":
            painter.drawRect(QRectF(-5.5, -2.5, 8, 8))
            painter.drawPolyline(QPolygonF([QPointF(-2.5, -3), QPointF(-2.5, -5.5),
                                             QPointF(5.5, -5.5), QPointF(5.5, 2.5), QPointF(3, 2.5)]))
        else:
            painter.drawLine(QPointF(-5.5, -5.5), QPointF(5.5, 5.5))
            painter.drawLine(QPointF(5.5, -5.5), QPointF(-5.5, 5.5))
        painter.end()
