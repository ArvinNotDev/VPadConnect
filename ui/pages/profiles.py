"""
Profiles Page – manage saved application settings profiles.

Provides a split-pane view: saved profiles on the left with action buttons,
and a details / settings summary on the right with editable description
and profile image support.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from ui.i18n import tr
from ui.desktop_palette import desktop_palette
from ui.icons import ICON_SIZE, SMALL_ICON_SIZE, icon
from ui.profile_thumbnail import profile_thumbnail


class CircularAvatar(QLabel):
    """Display an actual profile image and reclaim its space when unavailable."""

    def __init__(self, size: int = 64, parent=None):
        super().__init__(parent)
        self._image_path = None
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setScaledContents(False)
        self.hide()

    def set_image(self, path: str | None) -> None:
        self._image_path = path
        pixmap = profile_thumbnail(path, self.width(), self.devicePixelRatioF())
        self.setPixmap(pixmap)
        self.setVisible(not pixmap.isNull())
        self.update()

    def paintEvent(self, event) -> None:
        """Clip the displayed profile photo to a circle, independent of source shape."""
        pixmap = self.pixmap()
        if pixmap is None or pixmap.isNull():
            return

        diameter = min(self.width(), self.height())
        left = (self.width() - diameter) / 2
        top = (self.height() - diameter) / 2
        bounds = QRectF(left + 0.5, top + 0.5, diameter - 1, diameter - 1)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        clip = QPainterPath()
        clip.addEllipse(bounds)
        painter.setClipPath(clip)
        painter.drawPixmap(bounds, pixmap, QRectF(pixmap.rect()))

        painter.setClipping(False)
        painter.setPen(QPen(QColor(desktop_palette().control_border), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(bounds)
        painter.end()


class ProfilesPage(QWidget):
    """
    Main Profiles page widget.

    Signals:
        profile_loaded: Emitted with the profile name when a profile is
            successfully activated.
        profile_changed: Emitted when any profile metadata changes (name,
            description, image) so the sidebar avatar can refresh.
    """

    profile_loaded = Signal(str)
    profile_changed = Signal()

    def __init__(self, profile_manager, settings_manager) -> None:
        super().__init__()
        self.pm = profile_manager
        self.settings = settings_manager
        self._current_image_path = ""
        self._build_ui()
        self._connect_signals()
        self.refresh_list()
        self.apply_theme()
        self.apply_language()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("profiles_splitter")
        splitter.setChildrenCollapsible(False)

        # Profile list and management actions.
        left = QFrame()
        left.setObjectName("profileListPanel")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(14, 14, 14, 14)
        left_layout.setSpacing(9)

        header = QLabel("Your Profiles")
        header.setObjectName("profilesPageTitle")
        left_layout.addWidget(header)

        subtitle = QLabel("Settings collections for your setup")
        subtitle.setObjectName("profilesPageSubtitle")
        subtitle.setWordWrap(True)
        left_layout.addWidget(subtitle)

        create_row = QHBoxLayout()
        create_row.setSpacing(7)
        self.btn_new = QPushButton("New Profile")
        self.btn_new.setObjectName("profiles_new_btn")
        self.btn_new.setIcon(icon("plus", "#ffffff"))
        self.btn_new.setIconSize(ICON_SIZE)
        self.btn_new.setFixedHeight(36)
        self.btn_new.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        create_row.addWidget(self.btn_new, 1)

        self.btn_import = QPushButton("Import")
        self.btn_import.setObjectName("profiles_import_btn")
        self.btn_import.setIcon(icon("file-import", "#7486a6"))
        self.btn_import.setIconSize(SMALL_ICON_SIZE)
        self.btn_import.setFixedHeight(36)
        create_row.addWidget(self.btn_import)
        left_layout.addLayout(create_row)

        management_row = QHBoxLayout()
        management_row.setSpacing(6)
        self.btn_duplicate = QPushButton("Copy")
        self.btn_duplicate.setObjectName("profiles_manage_btn")
        self.btn_duplicate.setIcon(icon("copy", "#7486a6"))
        self.btn_duplicate.setIconSize(SMALL_ICON_SIZE)
        self.btn_duplicate.setFixedHeight(32)
        management_row.addWidget(self.btn_duplicate)
        self.btn_rename = QPushButton("Rename")
        self.btn_rename.setObjectName("profiles_manage_btn")
        self.btn_rename.setIcon(icon("pen", "#7486a6"))
        self.btn_rename.setIconSize(SMALL_ICON_SIZE)
        self.btn_rename.setFixedHeight(32)
        management_row.addWidget(self.btn_rename)
        management_row.addStretch(1)
        left_layout.addLayout(management_row)

        self.profile_list = QListWidget()
        self.profile_list.setObjectName("profiles_list")
        self.profile_list.setProperty("_i18n_dynamic", True)
        self.profile_list.setIconSize(ICON_SIZE)
        left_layout.addWidget(self.profile_list, 1)

        portable_row = QHBoxLayout()
        portable_row.setSpacing(6)
        self.btn_export = QPushButton("Export")
        self.btn_export.setObjectName("profiles_export_btn")
        self.btn_export.setIcon(icon("file-export", "#7486a6"))
        self.btn_export.setIconSize(SMALL_ICON_SIZE)
        self.btn_export.setFixedHeight(32)
        portable_row.addWidget(self.btn_export)
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setObjectName("profiles_delete_btn")
        self.btn_delete.setIcon(icon("trash", "#ff7777"))
        self.btn_delete.setIconSize(SMALL_ICON_SIZE)
        self.btn_delete.setFixedHeight(32)
        portable_row.addWidget(self.btn_delete)
        left_layout.addLayout(portable_row)

        # Scrollable profile details keep the layout usable in compact windows.
        detail_scroll = QScrollArea()
        detail_scroll.setObjectName("profileDetailScroll")
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setFrameShape(QFrame.Shape.NoFrame)

        right = QWidget()
        right.setObjectName("profileDetailContent")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(2, 0, 2, 0)
        right_layout.setSpacing(12)
        detail_scroll.setWidget(right)

        # Profile identity header.
        hero = QFrame()
        hero.setObjectName("profileHero")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(18, 16, 18, 16)
        hero_layout.setSpacing(18)

        self.avatar = CircularAvatar()
        self.avatar.setObjectName("profileAvatar")
        hero_layout.addWidget(self.avatar, alignment=Qt.AlignmentFlag.AlignVCenter)

        image_actions = QHBoxLayout()
        image_actions.setSpacing(5)
        self.btn_set_image = QPushButton("Set photo")
        self.btn_set_image.setObjectName("profiles_set_image_btn")
        self.btn_set_image.setIcon(icon("camera", "#7486a6"))
        self.btn_set_image.setIconSize(SMALL_ICON_SIZE)
        self.btn_set_image.setFixedHeight(28)
        image_actions.addWidget(self.btn_set_image)
        self.btn_remove_image = QPushButton()
        self.btn_remove_image.setObjectName("profiles_remove_image_btn")
        self.btn_remove_image.setIcon(icon("xmark", "#ff7777"))
        self.btn_remove_image.setIconSize(SMALL_ICON_SIZE)
        self.btn_remove_image.setFixedSize(28, 28)
        self.btn_remove_image.setToolTip("Remove profile image")
        image_actions.addWidget(self.btn_remove_image)
        image_actions.addStretch(1)

        identity = QVBoxLayout()
        identity.setSpacing(7)
        self.detail_title = QLabel("Select a profile")
        self.detail_title.setObjectName("profileName")
        self.detail_title.setProperty("_i18n_dynamic", True)
        self.detail_title.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_title.setWordWrap(True)
        identity.addWidget(self.detail_title)

        self.detail_status = QLabel("")
        self.detail_status.setObjectName("profileStatus")
        self.detail_status.setProperty("_i18n_dynamic", True)
        identity.addWidget(self.detail_status, alignment=Qt.AlignmentFlag.AlignLeft)
        identity.addLayout(image_actions)
        hero_layout.addLayout(identity, 1)
        right_layout.addWidget(hero)

        # Editable profile description.
        about_card = QFrame()
        about_card.setObjectName("profileSectionCard")
        about_layout = QVBoxLayout(about_card)
        about_layout.setContentsMargins(16, 14, 16, 14)
        about_layout.setSpacing(8)
        about_title = QLabel("About this profile")
        about_title.setObjectName("profileSectionTitle")
        about_layout.addWidget(about_title)

        self.detail_desc = QTextEdit()
        self.detail_desc.setObjectName("profileDescription")
        self.detail_desc.setPlaceholderText("Add a short description for this profile…")
        self.detail_desc.setFixedHeight(76)
        self.detail_desc.textChanged.connect(self._on_desc_text_changed)
        about_layout.addWidget(self.detail_desc)

        desc_btn_row = QHBoxLayout()
        desc_btn_row.addStretch(1)
        self.btn_save_desc = QPushButton("Save description")
        self.btn_save_desc.setObjectName("profiles_save_desc_btn")
        self.btn_save_desc.setIcon(icon("floppy-disk", "#7486a6"))
        self.btn_save_desc.setIconSize(SMALL_ICON_SIZE)
        self.btn_save_desc.setFixedHeight(30)
        self.btn_save_desc.setEnabled(False)
        desc_btn_row.addWidget(self.btn_save_desc)
        about_layout.addLayout(desc_btn_row)
        right_layout.addWidget(about_card)

        # Creation and modification information.
        meta_card = QFrame()
        meta_card.setObjectName("profileSectionCard")
        meta_layout = QHBoxLayout(meta_card)
        meta_layout.setContentsMargins(16, 13, 16, 13)
        meta_layout.setSpacing(18)
        self.detail_created = QLabel("Created: —")
        self.detail_created.setObjectName("profileMetaValue")
        self.detail_created.setProperty("_i18n_dynamic", True)
        self.detail_created.setWordWrap(True)
        meta_layout.addWidget(self.detail_created, 1)
        self.detail_modified = QLabel("Modified: —")
        self.detail_modified.setObjectName("profileMetaValue")
        self.detail_modified.setProperty("_i18n_dynamic", True)
        self.detail_modified.setWordWrap(True)
        meta_layout.addWidget(self.detail_modified, 1)
        right_layout.addWidget(meta_card)

        # Read-only settings overview.
        summary_card = QFrame()
        summary_card.setObjectName("profileSectionCard")
        summary_layout = QVBoxLayout(summary_card)
        summary_layout.setContentsMargins(16, 14, 16, 14)
        summary_layout.setSpacing(8)
        summary_title = QLabel("Settings Summary")
        summary_title.setObjectName("profileSectionTitle")
        summary_layout.addWidget(summary_title)
        self.detail_summary = QTextEdit()
        self.detail_summary.setObjectName("profileSettingsSummary")
        self.detail_summary.setReadOnly(True)
        self.detail_summary.setMinimumHeight(150)
        summary_layout.addWidget(self.detail_summary)
        right_layout.addWidget(summary_card)

        activate_row = QHBoxLayout()
        activate_row.addStretch(1)
        self.btn_load = QPushButton("Activate Profile")
        self.btn_load.setObjectName("profiles_activate_btn")
        self.btn_load.setMinimumWidth(166)
        self.btn_load.setMinimumHeight(36)
        self.btn_load.setProperty("_i18n_dynamic", True)
        self.btn_load.setEnabled(False)
        activate_row.addWidget(self.btn_load)
        right_layout.addLayout(activate_row)
        right_layout.addStretch(1)

        splitter.addWidget(left)
        splitter.addWidget(detail_scroll)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 5)
        splitter.setSizes([250, 560])
        root.addWidget(splitter)

    def apply_theme(self, theme_name: str | None = None) -> None:
        colors = desktop_palette(theme_name)
        for button, glyph in (
            (self.btn_import, "file-import"), (self.btn_export, "file-export"),
            (self.btn_duplicate, "copy"), (self.btn_rename, "pen"),
            (self.btn_set_image, "camera"), (self.btn_save_desc, "floppy-disk"),
            (self.btn_remove_image, "xmark"),
        ):
            button.setIcon(icon(glyph, colors.muted))
        self.btn_delete.setIcon(icon("trash", "#ffffff"))
        active = self.pm.get_active_profile_name()
        for row in range(self.profile_list.count()):
            item = self.profile_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == active:
                item.setIcon(icon("circle-check", colors.success))

    def apply_language(self) -> None:
        """Refresh dynamic labels without reselecting or discarding edits."""
        remove_label = self._t("Remove profile image")
        self.btn_remove_image.setToolTip(remove_label)
        self.btn_remove_image.setAccessibleName(remove_label)
        self.detail_desc.setPlaceholderText(self._t("Add a short description for this profile…"))
        active = self.pm.get_active_profile_name()
        for row in range(self.profile_list.count()):
            item = self.profile_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == active:
                item.setToolTip(self._t("Active profile"))
        name = self._selected_profile_name()
        if name is not None and (data := self.pm.get_profile(name)) is not None:
            self._update_detail_labels(data, name == active)
        else:
            self._clear_detail()

    def _t(self, text: str) -> str:
        return tr(text, self.settings.get_ui_language())

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        self.profile_list.currentRowChanged.connect(self._on_selection_changed)
        self.btn_new.clicked.connect(self._on_new)
        self.btn_duplicate.clicked.connect(self._on_duplicate)
        self.btn_rename.clicked.connect(self._on_rename)
        self.btn_delete.clicked.connect(self._on_delete)
        self.btn_import.clicked.connect(self._on_import)
        self.btn_export.clicked.connect(self._on_export)
        self.btn_load.clicked.connect(self._on_activate)
        self.btn_set_image.clicked.connect(self._on_set_image)
        self.btn_remove_image.clicked.connect(self._on_remove_image)
        self.btn_save_desc.clicked.connect(self._on_save_description)

    def _on_desc_text_changed(self) -> None:
        """Enable the save-description button when text changes."""
        name = self._selected_profile_name()
        if name is not None:
            self.btn_save_desc.setEnabled(True)

    # ------------------------------------------------------------------
    # Refresh / Selection
    # ------------------------------------------------------------------

    def refresh_list(self) -> None:
        """Reload the profile list from disk."""
        self.profile_list.clear()
        profiles = self.pm.list_profiles()
        active = self.pm.get_active_profile_name()

        for p in profiles:
            name = p.get("name", p.get("filename", "Unknown"))
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, name)

            if name == active:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setIcon(icon("circle-check", desktop_palette().success))
                item.setToolTip(self._t("Active profile"))
            self.profile_list.addItem(item)

        if self.profile_list.count():
            self._select_profile(active if active else profiles[0].get("name", ""))
        else:
            self._clear_detail()

    def _on_selection_changed(self, row: int) -> None:
        item = self.profile_list.item(row)
        if item is None:
            self._clear_detail()
            return

        name = item.data(Qt.UserRole)
        data = self.pm.get_profile(name)
        if data is None:
            self._clear_detail()
            return

        meta = data.get("_meta", {})
        active_name = self.pm.get_active_profile_name()

        self.detail_title.setText(name)
        self._update_detail_labels(data, name == active_name)
        self.detail_desc.setPlainText(meta.get("description", "") or "")
        self.btn_save_desc.setEnabled(False)

        img_path = self.pm.get_profile_image_path(name)
        self._current_image_path = img_path or ""
        self.avatar.set_image(img_path)
        self.btn_set_image.setEnabled(True)
        self.btn_remove_image.setEnabled(bool(img_path))

    def _update_detail_labels(self, data: dict, active: bool) -> None:
        meta = data.get("_meta", {})
        self.detail_status.setText(self._t("Active profile"))
        self.detail_status.setProperty("active", active)
        self.detail_status.setVisible(active)
        self.detail_status.style().unpolish(self.detail_status)
        self.detail_status.style().polish(self.detail_status)
        self.detail_created.setText(f"{self._t('Created')}: {meta.get('created', '—') or '—'}")
        self.detail_modified.setText(f"{self._t('Modified')}: {meta.get('modified', '—') or '—'}")
        self.detail_summary.setPlainText(self._format_summary(data))
        self.btn_load.setEnabled(not active)
        self.btn_load.setIcon(icon("check" if active else "bolt", "#ffffff"))
        self.btn_load.setIconSize(SMALL_ICON_SIZE)
        self.btn_load.setText(self._t("Active" if active else "Activate Profile"))

    def _clear_detail(self) -> None:
        self.detail_title.setText(self._t("Select a profile"))
        self.detail_status.hide()
        self.detail_desc.setPlainText("")
        self.btn_save_desc.setEnabled(False)
        self.detail_created.setText(f"{self._t('Created')}: —")
        self.detail_modified.setText(f"{self._t('Modified')}: —")
        self.detail_summary.clear()
        self.btn_load.setEnabled(False)
        self.btn_load.setIcon(icon("bolt", "#ffffff"))
        self.btn_load.setIconSize(SMALL_ICON_SIZE)
        self.btn_load.setText(self._t("Activate Profile"))
        self.avatar.set_image(None)
        self.btn_set_image.setEnabled(False)
        self.btn_remove_image.setEnabled(False)
        self._current_image_path = ""

    def _selected_profile_name(self) -> str | None:
        """Return the currently selected profile name, or None."""
        item = self.profile_list.currentItem()
        if item is None:
            return None
        return item.data(Qt.UserRole)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_new(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(
            self, "New Profile", "Profile name:", QLineEdit.Normal
        )
        if not ok or not name.strip():
            return

        name = name.strip()

        if self.pm.get_profile(name) is not None:
            QMessageBox.warning(
                self,
                "Profile Exists",
                f'A profile named "{name}" already exists.\n'
                "Please choose a different name.",
            )
            return

        if self.pm.save_profile(name, description=""):
            self.refresh_list()
            self._select_profile(name)
            self.profile_changed.emit()
        else:
            QMessageBox.critical(
                self, "Error", f'Failed to create profile "{name}".'
            )

    def _on_duplicate(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        source = self._selected_profile_name()
        if source is None:
            QMessageBox.information(
                self, "No Selection", "Select a profile to duplicate first."
            )
            return

        name, ok = QInputDialog.getText(
            self,
            "Duplicate Profile",
            "New profile name:",
            QLineEdit.Normal,
            f"{source} (copy)",
        )
        if not ok or not name.strip():
            return

        name = name.strip()
        if self.pm.get_profile(name) is not None:
            QMessageBox.warning(
                self,
                "Profile Exists",
                f'A profile named "{name}" already exists.',
            )
            return

        if self.pm.duplicate_profile(source, name):
            self.refresh_list()
            self._select_profile(name)
            self.profile_changed.emit()
        else:
            QMessageBox.critical(
                self, "Error", f'Failed to duplicate profile "{source}".'
            )

    def _on_rename(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        old_name = self._selected_profile_name()
        if old_name is None:
            QMessageBox.information(
                self, "No Selection", "Select a profile to rename first."
            )
            return

        new_name, ok = QInputDialog.getText(
            self, "Rename Profile", "New name:", QLineEdit.Normal, old_name
        )
        if not ok or not new_name.strip():
            return

        new_name = new_name.strip()
        if new_name == old_name:
            return

        if self.pm.get_profile(new_name) is not None:
            QMessageBox.warning(
                self,
                "Profile Exists",
                f'A profile named "{new_name}" already exists.',
            )
            return

        if self.pm.rename_profile(old_name, new_name):
            self.refresh_list()
            self._select_profile(new_name)
            self.profile_changed.emit()
        else:
            QMessageBox.critical(
                self, "Error", f'Failed to rename profile "{old_name}".'
            )

    def _on_delete(self) -> None:
        name = self._selected_profile_name()
        if name is None:
            QMessageBox.information(
                self, "No Selection", "Select a profile to delete first."
            )
            return

        active = self.pm.get_active_profile_name()

        if name == active:
            QMessageBox.warning(
                self,
                "Cannot Delete",
                "Cannot delete the currently active profile.\n"
                "Activate a different profile first.",
            )
            return

        confirm = QMessageBox.question(
            self,
            "Confirm Delete",
            f'Delete profile "{name}"?\n\nThis cannot be undone.',
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirm != QMessageBox.Yes:
            return

        if self.pm.delete_profile(name):
            self.refresh_list()
            self.profile_changed.emit()
        else:
            QMessageBox.critical(
                self, "Error", f'Failed to delete profile "{name}".'
            )

    def _on_export(self) -> None:
        name = self._selected_profile_name()
        if name is None:
            QMessageBox.information(
                self, "No Selection", "Select a profile to export first."
            )
            return

        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Profile",
            f"{name}.ibprofile",
            "VPadConnect Profile (*.ibprofile)",
        )
        if not path:
            return

        if self.pm.export_profile(name, path):
            QMessageBox.information(
                self,
                "Profile Exported",
                f'Profile "{name}" was exported successfully.',
            )
        else:
            QMessageBox.critical(self, "Error", "Failed to export profile.")

    def _on_import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Profile",
            "",
            "VPadConnect Profile (*.ibprofile *.json);;All Files (*)",
        )
        if not path:
            return

        imported_name = self.pm.import_profile(path)
        if imported_name is None:
            # A duplicate name is the common recoverable case.
            source_name = self.pm.get_import_profile_name(path) or Path(path).stem
            if self.pm.get_profile(source_name) is not None:
                confirm = QMessageBox.question(
                    self,
                    "Profile Exists",
                    f'A profile named "{source_name}" already exists. Overwrite it?',
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if confirm == QMessageBox.Yes:
                    imported_name = self.pm.import_profile(
                        path, overwrite=True
                    )

        if imported_name is None:
            QMessageBox.critical(
                self,
                "Import Failed",
                "The profile file is invalid or could not be imported.",
            )
            return

        self.refresh_list()
        self._select_profile(imported_name)
        self.profile_changed.emit()
        QMessageBox.information(
            self,
            "Profile Imported",
            f'Profile "{imported_name}" was imported successfully.',
        )

    def _on_activate(self) -> None:
        name = self._selected_profile_name()
        if name is None:
            return

        active = self.pm.get_active_profile_name()
        if name == active:
            return

        if self.pm.activate_profile(name):
            self.refresh_list()
            self._select_profile(name)
            self.profile_loaded.emit(name)
            self.profile_changed.emit()
        else:
            QMessageBox.critical(
                self, "Error", f'Failed to activate profile "{name}".'
            )

    def _on_set_image(self) -> None:
        name = self._selected_profile_name()
        if name is None:
            return

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Profile Image",
            "",
            "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp);;All Files (*)",
        )
        if not path:
            return

        if self.pm.set_profile_image(name, path):
            img = self.pm.get_profile_image_path(name)
            self._current_image_path = img or ""
            self.avatar.set_image(img)
            self.btn_remove_image.setEnabled(bool(img))
            self.profile_changed.emit()
        else:
            QMessageBox.critical(
                self, "Error", "Failed to set profile image."
            )

    def _on_remove_image(self) -> None:
        name = self._selected_profile_name()
        if name is None:
            return

        if self.pm.remove_profile_image(name):
            self._current_image_path = ""
            self.avatar.set_image(None)
            self.btn_remove_image.setEnabled(False)
            self.profile_changed.emit()

    def _on_save_description(self) -> None:
        name = self._selected_profile_name()
        if name is None:
            return

        desc = self.detail_desc.toPlainText().strip()
        if self.pm.update_profile_description(name, desc):
            self.btn_save_desc.setEnabled(False)
            self.profile_changed.emit()

    def _select_profile(self, name: str) -> None:
        """Select a profile in the list by name."""
        for i in range(self.profile_list.count()):
            item = self.profile_list.item(i)
            if item.data(Qt.UserRole) == name:
                self.profile_list.setCurrentItem(item)
                return

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _format_summary(self, data: dict) -> str:
        """Build a human-readable summary of a profile's settings."""
        lines: list[str] = []

        sections = {
            "device": "Device Settings",
            "ui": "UI Settings",
            "developer": "Developer Settings",
        }

        label_map = {
            "poll_interval_ms": "Input Poll Interval (ms)",
            "polling_rate": "Input Poll Interval (ms)",
            "auto_reconnect": "Auto Reconnect",
            "dpad_as_mouse": "D-Pad as Mouse",
            "mouse_mode": "Mouse Mode",
            "mouse_sensitivity": "Mouse Sensitivity",
            "left_stick_deadzone": "Left Stick Deadzone",
            "right_stick_deadzone": "Right Stick Deadzone",
            "left_stick_invert_x": "Left Stick Invert X",
            "left_stick_invert_y": "Left Stick Invert Y",
            "right_stick_invert_x": "Right Stick Invert X",
            "right_stick_invert_y": "Right Stick Invert Y",
            "invert_buttons": "Invert Buttons",
            "language": "Language",
            "theme": "Theme",
            "debug": "Debug",
            "raw_hid_debug": "Raw HID Debug",
            "log_to_file": "Log to File",
            "log_file_path": "Log File Path",
        }

        for section_key, section_label in sections.items():
            values = data.get(section_key)
            if not isinstance(values, dict):
                continue

            lines.append(f"── {section_label} ──")
            for key, value in values.items():
                display_label = label_map.get(
                    key, key.replace("_", " ").title()
                )
                display_value = value
                if value in ("true", "false"):
                    display_value = "Enabled" if value == "true" else "Disabled"
                lines.append(f"  {display_label}: {display_value}")
            lines.append("")

        return "\n".join(lines) if lines else "No settings recorded."
