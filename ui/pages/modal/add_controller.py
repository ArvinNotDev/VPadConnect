"""Physical HID controller selection dialog."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from ui.animations import AnimatedDialog
from ui.desktop_palette import desktop_palette
from ui.i18n import apply_translations, tr
from ui.icons import SMALL_ICON_SIZE, icon


class AddControllerDialog(AnimatedDialog):
    """Select a detected physical HID device and its virtual output target."""

    refresh_requested = Signal()

    def __init__(self, parent=None, *, language: str = "eng"):
        super().__init__(parent)
        self._language = language
        self.setObjectName("addControllerDialog")
        self.setWindowTitle("Add a physical controller")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumSize(530, 360)
        self.resize(660, 440)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)

        title = QLabel("Add a physical controller")
        title.setObjectName("dialogTitle")
        root.addWidget(title)

        subtitle = QLabel("Choose a connected HID controller and the virtual output it should control.")
        subtitle.setObjectName("dialogSubtitle")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        columns = QGridLayout()
        columns.setHorizontalSpacing(12)
        columns.setVerticalSpacing(6)
        columns.setColumnStretch(1, 3)
        columns.setColumnStretch(3, 2)
        columns.setRowStretch(1, 1)
        physical_title = QLabel("Detected devices")
        physical_title.setObjectName("sectionTitle")
        columns.addWidget(physical_title, 0, 0)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setObjectName("refreshHidButton")
        self.refresh_button.setIconSize(SMALL_ICON_SIZE)
        self.refresh_button.setToolTip(tr("Scan connected HID controllers again", language))
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        columns.addWidget(self.refresh_button, 0, 1, Qt.AlignmentFlag.AlignRight)

        self.hid_list = QListWidget()
        self.hid_list.setProperty("_i18n_dynamic", True)
        self.hid_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.hid_list.setWordWrap(True)
        self.hid_list.setAccessibleName(tr("Detected devices", language))
        columns.addWidget(self.hid_list, 1, 0, 1, 2)

        output_title = QLabel("Emulation output")
        output_title.setObjectName("sectionTitle")
        columns.addWidget(output_title, 0, 2, 1, 2)
        self.emu_list = QListWidget()
        self.emu_list.setProperty("_i18n_dynamic", True)
        self.emu_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.emu_list.setAccessibleName(tr("Emulation output", language))
        columns.addWidget(self.emu_list, 1, 2, 1, 2)
        root.addLayout(columns, 1)

        helper = QLabel("Use Remote Companion to add a phone or tablet.")
        helper.setObjectName("helperText")
        helper.setWordWrap(True)
        root.addWidget(helper)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            orientation=Qt.Orientation.Horizontal,
        )
        self._accept_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._accept_button.setText("Add Controller")
        self._accept_button.setObjectName("addControllerConfirm")
        self._accept_button.setProperty("uiRole", "primary")
        self._accept_button.setIcon(icon("plus", "#ffffff"))
        self._accept_button.setIconSize(SMALL_ICON_SIZE)
        self._accept_button.setEnabled(False)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.hid_list.currentItemChanged.connect(self._update_accept_state)
        self.emu_list.currentItemChanged.connect(self._update_accept_state)
        apply_translations(self, language)
        self.apply_theme()

    def apply_theme(self, theme_name: str | None = None) -> None:
        self.refresh_button.setIcon(icon("arrows-rotate", desktop_palette(theme_name).accent_text))

    def set_hid_devices(self, labels: list[str]) -> None:
        """Replace detected HID devices while preserving the selected item."""
        current = self.hid_list.currentItem()
        previous = current.text() if current is not None else None
        self.hid_list.clear()
        if not labels:
            placeholder = QListWidgetItem(tr(
                "No compatible controller found. Connect one and press Refresh.", self._language,
            ))
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self.hid_list.addItem(placeholder)
        else:
            self.hid_list.addItems(labels)
            self.hid_list.setCurrentRow(labels.index(previous) if previous in labels else 0)
        self._update_accept_state()

    def _update_accept_state(self, *_args) -> None:
        item = self.hid_list.currentItem()
        selectable = bool(
            item is not None
            and item.flags() & Qt.ItemFlag.ItemIsSelectable
            and item.flags() & Qt.ItemFlag.ItemIsEnabled
        )
        self._accept_button.setEnabled(selectable and self.emu_list.currentItem() is not None)

    def add_output(self, output: str) -> None:
        item = QListWidgetItem(tr(output, self._language))
        item.setData(Qt.ItemDataRole.UserRole, output)
        self.emu_list.addItem(item)

    def get_selections(self):
        """Return device and output identifiers, not translated display labels."""
        hid_item = self.hid_list.currentItem()
        emu_item = self.emu_list.currentItem()
        output = (emu_item.data(Qt.ItemDataRole.UserRole) or emu_item.text()) if emu_item else None
        if hid_item is None or not (hid_item.flags() & Qt.ItemFlag.ItemIsSelectable):
            return None, output
        return hid_item.text(), output
