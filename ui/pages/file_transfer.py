"""Desktop file transfer workspace and native file manager dialog."""
from __future__ import annotations

import logging
import shutil
from pathlib import Path

from PySide6.QtCore import QDir, QObject, QRunnable, QThreadPool, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QFileSystemModel,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTreeView,
    QVBoxLayout,
    QWidget,
)
from ui.desktop_palette import desktop_palette

logger = logging.getLogger("vpadconnect.ui.file_transfer")


class _FileHashSignals(QObject):
    finished = Signal(str, int, int, str)


class _FileHashTask(QRunnable):
    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        self.signals = _FileHashSignals()

    def run(self) -> None:
        import hashlib

        try:
            if self.path.is_symlink():
                raise OSError("Symbolic links cannot be sent directly.")
            before = self.path.stat()
            digest = hashlib.sha256()
            with self.path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            after = self.path.stat()
            if (
                before.st_size != after.st_size
                or before.st_mtime_ns != after.st_mtime_ns
            ):
                raise OSError("The selected file changed while its hash was being calculated.")
            self.signals.finished.emit(
                digest.hexdigest(),
                before.st_size,
                before.st_mtime_ns,
                "",
            )
        except OSError as error:
            self.signals.finished.emit("", 0, 0, str(error))


class _FolderScanSignals(QObject):
    finished = Signal(int, object, str)


class _FolderScanTask(QRunnable):
    def __init__(self, generation: int, directory: Path):
        super().__init__()
        self.generation = generation
        self.directory = directory
        self.signals = _FolderScanSignals()

    def run(self) -> None:
        try:
            entries = []
            for path in self.directory.iterdir():
                if path.is_symlink() or path.name.startswith("."):
                    continue
                try:
                    stat = path.stat()
                    is_directory = path.is_dir()
                    size = 0 if is_directory else stat.st_size
                except OSError:
                    is_directory = False
                    size = -1
                entries.append({
                    "path": str(path),
                    "name": path.name,
                    "is_directory": is_directory,
                    "size": size,
                })
            entries.sort(
                key=lambda item: (not item["is_directory"], item["name"].casefold())
            )
            self.signals.finished.emit(self.generation, entries, "")
        except OSError as error:
            self.signals.finished.emit(self.generation, [], str(error))


class TransferFileManagerDialog(QDialog):
    """Explorer-style local file browser used to inspect and choose a destination."""

    def __init__(self, initial_path: str | Path, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("transferFileManager")
        self.setWindowTitle("File Manager")
        self.setModal(True)
        self.setMinimumSize(820, 560)
        self.resize(1040, 680)

        self._current_path = Path(initial_path).expanduser()
        if not self._current_path.is_dir():
            fallback = Path.home() / "Downloads"
            self._current_path = fallback if fallback.is_dir() else Path.home()
        self._history: list[Path] = []
        self._history_index = -1
        self.selected_directory: str | None = None
        self._palette = desktop_palette()

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        heading = QHBoxLayout()
        title_column = QVBoxLayout()
        title = QLabel("File Manager")
        title.setObjectName("fileManagerTitle")
        subtitle = QLabel("Browse folders, inspect files and choose your receive location.")
        subtitle.setObjectName("mutedText")
        title_column.addWidget(title)
        title_column.addWidget(subtitle)
        heading.addLayout(title_column, 1)
        self.open_explorer_button = QPushButton("Open in Explorer")
        self.open_explorer_button.clicked.connect(self._open_in_explorer)
        heading.addWidget(self.open_explorer_button)
        root.addLayout(heading)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.back_button = QPushButton("Back")
        self.up_button = QPushButton("Up")
        self.refresh_button = QPushButton("Refresh")
        self.new_folder_button = QPushButton("New folder")
        self.back_button.clicked.connect(self._go_back)
        self.up_button.clicked.connect(self._go_up)
        self.refresh_button.clicked.connect(self._refresh)
        self.new_folder_button.clicked.connect(self._create_folder)
        for button in (self.back_button, self.up_button, self.refresh_button, self.new_folder_button):
            toolbar.addWidget(button)
        self.address = QLineEdit()
        self.address.setPlaceholderText("Enter a folder path")
        self.address.returnPressed.connect(self._go_to_address)
        toolbar.addWidget(self.address, 1)
        root.addLayout(toolbar)

        search_row = QHBoxLayout()
        search_label = QLabel("Search")
        search_label.setObjectName("mutedText")
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Filter items in this folder")
        self.search.textChanged.connect(self._apply_search)
        search_row.addWidget(search_label)
        search_row.addWidget(self.search, 1)
        root.addLayout(search_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        self.quick_access = QListWidget()
        self.quick_access.setObjectName("fileManagerQuickAccess")
        self.quick_access.setMinimumWidth(164)
        self.quick_access.setMaximumWidth(220)
        self.quick_access.itemClicked.connect(self._open_quick_access)
        self._populate_quick_access()
        splitter.addWidget(self.quick_access)

        self.model = QFileSystemModel(self)
        self.model.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot)
        self.model.setReadOnly(True)
        self.model.setNameFilterDisables(False)
        self.model.setRootPath(QDir.rootPath())

        self.files = QTreeView()
        self.files.setObjectName("fileManagerFiles")
        self.files.setModel(self.model)
        self.files.setRootIsDecorated(False)
        self.files.setItemsExpandable(False)
        self.files.setUniformRowHeights(True)
        self.files.setAlternatingRowColors(True)
        self.files.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.files.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.files.setSortingEnabled(True)
        self.files.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.files.doubleClicked.connect(self._activate_file)
        self.files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.files.customContextMenuRequested.connect(self._show_file_context_menu)
        self.files.header().setStretchLastSection(False)
        self.files.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.files.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.files.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.files.header().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.files.setColumnWidth(1, 100)
        self.files.setColumnWidth(2, 130)
        self.files.setColumnWidth(3, 160)
        splitter.addWidget(self.files)
        splitter.setSizes([190, 800])
        root.addWidget(splitter, 1)

        footer = QHBoxLayout()
        self.location_label = QLabel()
        self.location_label.setObjectName("mutedText")
        footer.addWidget(self.location_label, 1)
        self.cancel_button = QPushButton("Cancel")
        self.use_folder_button = QPushButton("Use This Folder")
        self.use_folder_button.setObjectName("primaryAction")
        self.cancel_button.clicked.connect(self.reject)
        self.use_folder_button.clicked.connect(self._choose_folder)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.use_folder_button)
        root.addLayout(footer)

        self.setStyleSheet(self._build_stylesheet())
        self.navigate(self._current_path, add_history=True)

    def _build_stylesheet(self) -> str:
        p = self._palette
        return f"""
            QDialog#transferFileManager {{
                background: {p.canvas};
                color: {p.text};
            }}
            QLabel#fileManagerTitle {{
                color: {p.text};
                font-size: 19px;
                font-weight: 700;
            }}
            QLabel#mutedText {{ color: {p.muted}; }}
            QLineEdit {{
                background: {p.surface};
                color: {p.text};
                border: 1px solid {p.border};
                border-radius: 8px;
                padding: 8px 10px;
                selection-background-color: {p.selected};
            }}
            QListWidget#fileManagerQuickAccess,
            QTreeView#fileManagerFiles {{
                background: {p.surface};
                color: {p.text};
                border: 1px solid {p.border};
                border-radius: 10px;
                outline: none;
            }}
            QListWidget#fileManagerQuickAccess {{ padding: 6px; }}
            QListWidget#fileManagerQuickAccess::item {{
                padding: 9px 10px;
                border-radius: 7px;
            }}
            QListWidget#fileManagerQuickAccess::item:selected,
            QTreeView#fileManagerFiles::item:selected {{
                background: {p.selected};
                color: {p.text};
            }}
            QTreeView#fileManagerFiles::item {{
                padding: 5px 3px;
                border-bottom: 1px solid {p.border};
            }}
            QHeaderView::section {{
                background: {p.inset};
                color: {p.muted};
                border: none;
                border-bottom: 1px solid {p.border};
                padding: 8px 6px;
                font-weight: 600;
            }}
            QPushButton {{
                background: {p.surface};
                color: {p.text};
                border: 1px solid {p.control_border};
                border-radius: 8px;
                padding: 8px 12px;
                min-height: 18px;
            }}
            QPushButton:hover {{ background: {p.hover}; }}
            QPushButton:pressed {{ background: {p.pressed}; }}
            QPushButton#primaryAction {{
                background: {p.primary};
                color: white;
                border-color: {p.primary};
                font-weight: 600;
                padding-left: 18px;
                padding-right: 18px;
            }}
            QPushButton#primaryAction:hover {{ background: {p.primary_hover}; }}
        """

    def _add_quick_location(self, label: str, path: Path) -> None:
        if path.is_dir():
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self.quick_access.addItem(item)

    def _populate_quick_access(self) -> None:
        self._add_quick_location("Home", Path.home())
        for label, folder in (
            ("Desktop", "Desktop"),
            ("Documents", "Documents"),
            ("Downloads", "Downloads"),
            ("Pictures", "Pictures"),
        ):
            self._add_quick_location(label, Path.home() / folder)

        for drive in QDir.drives():
            self._add_quick_location(drive.absoluteFilePath(), Path(drive.absoluteFilePath()))

    def navigate(self, path: str | Path, *, add_history: bool = True) -> None:
        target = Path(path).expanduser()
        try:
            if not target.is_dir():
                QMessageBox.information(self, "File Manager", "This folder is unavailable.")
                return
            target = target.resolve()
        except OSError as error:
            QMessageBox.warning(self, "File Manager", f"Could not open this folder:\n{error}")
            return

        self._current_path = target
        if add_history:
            self._history = self._history[: self._history_index + 1]
            self._history.append(target)
            self._history_index = len(self._history) - 1
        self.address.setText(str(target))
        self.files.setRootIndex(self.model.index(str(target)))
        self.back_button.setEnabled(self._history_index > 0)
        self.up_button.setEnabled(target.parent != target)
        self._refresh_item_count()

    def _refresh_item_count(self) -> None:
        # QFileSystemModel enumerates the folder asynchronously.
        self.location_label.setText(str(self._current_path))

    def _go_back(self) -> None:
        if self._history_index <= 0:
            return
        self._history_index -= 1
        self.navigate(self._history[self._history_index], add_history=False)

    def _go_up(self) -> None:
        parent = self._current_path.parent
        if parent != self._current_path:
            self.navigate(parent)

    def _go_to_address(self) -> None:
        self.navigate(self.address.text())

    def _refresh(self) -> None:
        self.files.setRootIndex(self.model.index(str(self._current_path)))
        self._refresh_item_count()

    def _apply_search(self, value: str) -> None:
        query = value.strip()
        self.model.setNameFilters([f"*{query}*"] if query else [])

    def _open_quick_access(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            self.navigate(str(path))

    def _selected_path(self) -> Path | None:
        index = self.files.currentIndex()
        if not index.isValid():
            return None
        value = self.model.filePath(index.siblingAtColumn(0))
        return Path(value) if value else None

    def _activate_file(self, index) -> None:
        path = Path(self.model.filePath(index.siblingAtColumn(0)))
        if path.is_dir():
            self.navigate(path)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _show_file_context_menu(self, position) -> None:
        index = self.files.indexAt(position)
        if index.isValid():
            self.files.setCurrentIndex(index)
        path = self._selected_path()
        menu = QMenu(self)
        open_action = menu.addAction("Open")
        reveal_action = menu.addAction("Open containing folder")
        menu.addSeparator()
        rename_action = menu.addAction("Rename")
        delete_action = menu.addAction("Delete")
        selected = menu.exec(self.files.viewport().mapToGlobal(position))
        if selected == open_action and path is not None:
            if path.is_dir():
                self.navigate(path)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        elif selected == reveal_action and path is not None:
            target = path if path.is_dir() else path.parent
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        elif selected == rename_action and path is not None:
            self._rename_path(path)
        elif selected == delete_action and path is not None:
            self._delete_path(path)

    def _create_folder(self) -> None:
        name, accepted = QInputDialog.getText(self, "New folder", "Folder name:")
        if not accepted:
            return
        name = name.strip()
        if not name or name in {".", ".."} or any(char in name for char in ("/", "\\", "\0")):
            QMessageBox.warning(self, "New folder", "Enter a valid folder name.")
            return
        try:
            (self._current_path / name).mkdir()
            self._refresh()
        except FileExistsError:
            QMessageBox.information(self, "New folder", "An item with that name already exists.")
        except OSError as error:
            QMessageBox.warning(self, "New folder", f"Could not create the folder:\n{error}")

    def _rename_path(self, path: Path) -> None:
        name, accepted = QInputDialog.getText(
            self, "Rename item", "New name:", text=path.name
        )
        if not accepted:
            return
        name = name.strip()
        if (
            not name or name in {".", ".."}
            or any(char in name for char in ("/", "\\", "\0"))
        ):
            QMessageBox.warning(self, "Rename item", "Enter a valid file or folder name.")
            return
        target = path.with_name(name)
        if target.exists():
            QMessageBox.warning(self, "Rename item", "An item with that name already exists.")
            return
        try:
            path.rename(target)
            self._refresh()
        except OSError as error:
            QMessageBox.warning(self, "Rename item", f"Could not rename this item:\n{error}")

    def _delete_path(self, path: Path) -> None:
        if path.is_symlink():
            QMessageBox.warning(self, "Delete item", "Symbolic links cannot be deleted here.")
            return
        answer = QMessageBox.question(
            self,
            "Delete item",
            f"Permanently delete this item?\n\n{path.name}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
            self._refresh()
        except OSError as error:
            QMessageBox.warning(self, "Delete item", f"Could not delete this item:\n{error}")

    def _open_in_explorer(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._current_path)))

    def _choose_folder(self) -> None:
        selected = self._selected_path()
        target = selected if selected is not None and selected.is_dir() else self._current_path
        try:
            if not target.is_dir():
                raise OSError("Folder is unavailable")
            self.selected_directory = str(target.resolve())
        except OSError:
            QMessageBox.warning(self, "File Manager", "Choose an available folder.")
            return
        self.accept()


class FileTransferPage(QWidget):
    request_opened = Signal(object)

    def __init__(self, web_remote_page, parent=None):
        super().__init__(parent)
        self.remote = web_remote_page
        self._requests: dict[str, dict] = {}
        self._folder_scan_generation = 0
        self._folder_scan_active = False
        self._pending_folder_scan: tuple[int, Path] | None = None
        self._folder_scan_task: _FolderScanTask | None = None
        self._send_in_progress = False
        self._pending_send_path: Path | None = None
        self._pending_session_id: str | None = None
        self._hash_task: _FileHashTask | None = None
        self._thread_pool = QThreadPool.globalInstance()
        self.setObjectName("fileTransferPage")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 18)
        root.setSpacing(14)

        p = desktop_palette()
        self.setStyleSheet(f"""
            QFrame#transferPanel {{
                background: {p.surface};
                border: 1px solid {p.border};
                border-radius: 12px;
            }}
            QLabel#transferTitle {{
                color: {p.text};
                font-size: 21px;
                font-weight: 700;
            }}
            QLabel#transferMuted {{ color: {p.muted}; }}
            QListWidget {{
                background: transparent;
                border: none;
                color: {p.text};
                outline: none;
            }}
            QListWidget::item {{
                background: {p.inset};
                border: 1px solid {p.border};
                border-radius: 8px;
                margin: 3px 1px;
                padding: 7px;
            }}
        """)

        hero = QFrame()
        hero.setObjectName("transferPanel")
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(18, 15, 18, 15)
        hero_layout.setSpacing(5)
        title = QLabel("File Transfer")
        title.setObjectName("transferTitle")
        subtitle = QLabel("Send files securely, review every incoming request and manage your receive folder.")
        subtitle.setObjectName("transferMuted")
        hero_layout.addWidget(title)
        hero_layout.addWidget(subtitle)
        root.addWidget(hero)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.send_button = QPushButton("Send file to mobile")
        self.send_button.clicked.connect(self._send_file)
        self._send_status = QLabel("")
        self._send_status.setObjectName("transferMuted")
        self.manager_button = QPushButton("Open File Manager")
        self.manager_button.clicked.connect(self._open_file_manager)
        self.choose_button = QPushButton("Change receive folder")
        self.choose_button.clicked.connect(self._choose_destination)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(self.send_button)
        actions.addWidget(self._send_status)
        actions.addWidget(self.manager_button)
        actions.addWidget(self.choose_button)
        actions.addStretch(1)
        actions.addWidget(refresh)
        root.addLayout(actions)

        self.destination_note = QLabel()
        self.destination_note.setObjectName("transferMuted")
        self.destination_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.destination_note)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        requests_panel, self.requests = self._create_panel_list("Incoming requests and active transfers")
        history_panel, self.history = self._create_panel_list("Transfer history")
        folder_panel, self.folder_files = self._create_panel_list("Receive folder")
        self.history.itemDoubleClicked.connect(self._open_history_item)
        self.folder_files.itemDoubleClicked.connect(self._open_folder_item)
        splitter.addWidget(requests_panel)
        splitter.addWidget(history_panel)
        splitter.addWidget(folder_panel)
        splitter.setSizes([460, 360, 360])
        root.addWidget(splitter, 1)

        self.note = QLabel("")
        self.note.setObjectName("transferMuted")
        root.addWidget(self.note)

        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self.refresh()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start()
        self.refresh()

    def _create_panel_list(self, heading: str) -> tuple[QFrame, QListWidget]:
        panel = QFrame()
        panel.setObjectName("transferPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
        title = QLabel(heading)
        title.setStyleSheet("font-weight: 650;")
        layout.addWidget(title)
        widget = QListWidget()
        widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        widget.setMinimumHeight(190)
        layout.addWidget(widget, 1)
        return panel, widget

    def _downloads_directory(self) -> Path:
        return self.remote.web_server._downloads_directory()

    def _choose_destination(self) -> None:
        current = self._downloads_directory()
        directory = QFileDialog.getExistingDirectory(
            self, "Choose received files folder", str(current)
        )
        if directory and self.remote.web_server.set_transfer_destination(directory):
            self.note.setText("Receive folder updated.")
            self.refresh()
        elif directory:
            QMessageBox.warning(self, "File Transfer", "The selected folder could not be saved.")

    def _open_file_manager(self) -> None:
        current = self._downloads_directory()
        if not current.is_dir():
            QMessageBox.warning(
                self,
                "Receive folder unavailable",
                "The configured receive folder is missing or inaccessible. Choose an available folder in File Manager.",
            )
        dialog = TransferFileManagerDialog(current, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_directory:
            if not self.remote.web_server.set_transfer_destination(dialog.selected_directory):
                QMessageBox.warning(
                    self, "File Transfer",
                    "The selected folder is no longer available or cannot be used.",
                )
                return
            self.note.setText("Receive folder updated.")
            self.refresh()

    def refresh(self) -> None:
        server = getattr(self.remote, "web_server", None)
        if server is None:
            return
        try:
            requests = server.pending_transfer_requests_snapshot()
            history = server.transfer_history_snapshot()
            destination = server._downloads_directory()
        except Exception:
            logger.exception("Could not refresh the File Transfer workspace")
            self.note.setText("Could not refresh transfer information. Check the log for details.")
            return

        selected_request_id = (
            self.requests.currentItem().data(Qt.ItemDataRole.UserRole)
            if self.requests.currentItem() else None
        )
        self._requests = {str(item["request_id"]): item for item in requests}
        self.requests.clear()
        for item in reversed(requests):
            direction = "Phone → PC" if item.get("direction") == "mobile_to_pc" else "PC → Phone"
            summary_text = (
                f"{item.get('device_name', 'Mobile device')}  ·  {direction}\n"
                f"{item.get('name', 'File')}  ·  {self._size(item.get('size', 0))}\n"
                f"{str(item.get('status', 'waiting')).replace('_', ' ').title()}"
            )
            row = QListWidgetItem()
            row.setData(Qt.ItemDataRole.UserRole, item.get("request_id"))
            self.requests.addItem(row)

            card = QWidget()
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(8, 6, 8, 6)
            card_layout.setSpacing(5)
            summary = QLabel(summary_text)
            summary.setWordWrap(True)
            card_layout.addWidget(summary)

            status = item.get("status")
            if status == "waiting" and item.get("direction") == "mobile_to_pc":
                action_row = QHBoxLayout()
                action_row.addStretch(1)
                accept = QPushButton("Accept")
                decline = QPushButton("Decline")
                request_id = str(item["request_id"])
                accept.clicked.connect(lambda _=False, rid=request_id: self._decide(rid, True))
                decline.clicked.connect(lambda _=False, rid=request_id: self._decide(rid, False))
                action_row.addWidget(accept)
                action_row.addWidget(decline)
                card_layout.addLayout(action_row)
            elif status == "waiting":
                waiting = QLabel("Waiting for phone approval")
                waiting.setObjectName("transferMuted")
                card_layout.addWidget(waiting)
            elif status == "transferring":
                progress = QProgressBar()
                total = max(1, int(item.get("size", 0)))
                transferred = max(0, int(item.get("transferred", 0)))
                progress.setRange(0, 1000)
                progress.setValue(min(1000, int(1000 * transferred / total)))
                progress.setFormat(f"{self._size(transferred)} / {self._size(total)}")
                card_layout.addWidget(progress)

            if status in {"waiting", "accepted", "transferring"} and (
                item.get("direction") == "pc_to_mobile"
                or status in {"accepted", "transferring"}
            ):
                cancel_row = QHBoxLayout()
                cancel_row.addStretch(1)
                cancel = QPushButton("Cancel transfer")
                request_id = str(item["request_id"])
                cancel.clicked.connect(
                    lambda _=False, rid=request_id: self._cancel_request(rid)
                )
                cancel_row.addWidget(cancel)
                card_layout.addLayout(cancel_row)

            row.setSizeHint(card.sizeHint())
            self.requests.setItemWidget(row, card)
            if item.get("request_id") == selected_request_id:
                self.requests.setCurrentItem(row)

        self.history.clear()
        for item in history:
            direction = "Received" if item.get("direction") == "mobile_to_pc" else "Sent"
            presence = "Available" if item.get("available") else "No longer available"
            row = QListWidgetItem(
                f"{direction}  ·  {item.get('name', 'File')}\n"
                f"{self._size(item.get('size', 0))}  ·  {presence}"
            )
            row.setData(Qt.ItemDataRole.UserRole, item.get("location"))
            row.setData(Qt.ItemDataRole.UserRole + 1, bool(item.get("available")))
            self.history.addItem(row)

        self._refresh_folder_contents(destination)

        if destination.is_dir():
            self.destination_note.setText(f"Receiving to: {destination}")
        else:
            self.destination_note.setText(
                f"Receive folder unavailable: {destination}  ·  Choose a new folder."
            )
        self.note.setText(
            f"{len(requests)} requests/transfers  ·  {len(history)} history records"
        )

    def _refresh_folder_contents(self, directory: Path) -> None:
        self._folder_scan_generation += 1
        generation = self._folder_scan_generation
        if self._folder_scan_active:
            self._pending_folder_scan = (generation, directory)
            return
        self._start_folder_scan(generation, directory)

    def _start_folder_scan(self, generation: int, directory: Path) -> None:
        self._folder_scan_active = True
        task = _FolderScanTask(generation, directory)
        task.signals.finished.connect(self._on_folder_scan_finished)
        self._folder_scan_task = task
        self._thread_pool.start(task)

    def _on_folder_scan_finished(
        self, generation: int, entries: list[dict], error: str
    ) -> None:
        self._folder_scan_active = False
        self._folder_scan_task = None
        if generation == self._folder_scan_generation:
            self.folder_files.clear()
            if error:
                self.folder_files.addItem(
                    f"Receive folder could not be read: {error}"
                )
            elif not entries:
                self.folder_files.addItem("No files in the receive folder yet.")
            else:
                for entry in entries:
                    size = entry["size"]
                    label = (
                        "Folder"
                        if entry["is_directory"]
                        else "Unavailable"
                        if size < 0
                        else self._size(size)
                    )
                    symbol = "▸" if entry["is_directory"] else "•"
                    row = QListWidgetItem(
                        f"{symbol}  {entry['name']}\n{label}"
                    )
                    row.setData(Qt.ItemDataRole.UserRole, entry["path"])
                    self.folder_files.addItem(row)

        pending = self._pending_folder_scan
        self._pending_folder_scan = None
        if pending is not None:
            self._start_folder_scan(*pending)

    @staticmethod
    def _size(value) -> str:
        amount = max(0, int(value or 0))
        if amount < 1024:
            return f"{amount} B"
        if amount < 1024 * 1024:
            return f"{amount / 1024:.1f} KB"
        if amount < 1024 * 1024 * 1024:
            return f"{amount / (1024 * 1024):.1f} MB"
        return f"{amount / (1024 * 1024 * 1024):.2f} GB"

    def _open_history_item(self, item: QListWidgetItem) -> None:
        if not item.data(Qt.ItemDataRole.UserRole + 1):
            QMessageBox.information(self, "File Transfer", "This file is no longer available.")
            return
        self._open_location(item.data(Qt.ItemDataRole.UserRole))

    def _open_folder_item(self, item: QListWidgetItem) -> None:
        self._open_location(item.data(Qt.ItemDataRole.UserRole))

    @staticmethod
    def _open_location(value: str | None) -> None:
        if value:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(value)))

    def _decide(self, request_id: str, accepted: bool) -> None:
        if self.remote.web_server.resolve_transfer_request(request_id, accepted):
            self.request_opened.emit({
                "request_id": request_id,
                "status": "accepted" if accepted else "declined",
            })
            self.refresh()
        else:
            QMessageBox.warning(
                self, "File Transfer",
                "This request has expired, was already answered, or the device disconnected.",
            )

    def open_request(self, request_id: str) -> None:
        for row in range(self.requests.count()):
            item = self.requests.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == request_id:
                self.requests.setCurrentItem(item)
                self.requests.scrollToItem(item)
                return

    def _send_file(self) -> None:
        if self._send_in_progress:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose a file to send")
        if not path:
            return
        sessions = self.remote.web_server.sessions_snapshot()
        eligible = [
            item for item in sessions
            if item.get("stream_connected") and item.get("file_transfer_enabled")
        ]
        if not eligible:
            QMessageBox.information(
                self, "File Transfer",
                "Connect a mobile device and enable File Transfer permission first.",
            )
            return
        choices = [
            f"{item.get('name', 'Mobile device')} ({item.get('session_id', '')})"
            for item in eligible
        ]
        choice, accepted = QInputDialog.getItem(
            self, "Send to mobile", "Choose a connected device:", choices, 0, False
        )
        if not accepted:
            return

        self._pending_send_path = Path(path)
        self._pending_session_id = str(eligible[choices.index(choice)]["session_id"])
        self._send_in_progress = True
        self.send_button.setEnabled(False)
        self._send_status.setText(f"Preparing {Path(path).name}…")
        task = _FileHashTask(Path(path))
        task.signals.finished.connect(self._on_file_hash_ready)
        self._hash_task = task
        self._thread_pool.start(task)

    def _on_file_hash_ready(
        self,
        content_hash: str,
        expected_size: int,
        expected_mtime_ns: int,
        error: str,
    ) -> None:
        path = self._pending_send_path
        session_id = self._pending_session_id
        self._hash_task = None
        self._pending_send_path = None
        self._pending_session_id = None
        self._send_in_progress = False
        self.send_button.setEnabled(True)
        if error or path is None or session_id is None:
            self._send_status.setText("Could not prepare the selected file.")
            QMessageBox.warning(
                self, "File Transfer",
                f"Could not prepare the selected file: {error or 'Invalid send request.'}",
            )
            return

        request_id = self.remote.web_server.create_pc_transfer_request(
            session_id,
            path,
            content_hash=content_hash,
            expected_size=expected_size,
            expected_mtime_ns=expected_mtime_ns,
        )
        if request_id is None:
            self._send_status.setText("Request could not be created.")
            QMessageBox.warning(
                self, "File Transfer",
                "Could not create the request. Check the device connection and permission.",
            )
            return
        self._send_status.setText(f"Waiting for mobile approval · {path.name}")
        self.refresh()
        self.open_request(request_id)

    def _cancel_request(self, request_id: str) -> None:
        if self.remote.web_server.cancel_transfer_request(request_id):
            self.note.setText("Cancellation sent to the connected device.")
            self.refresh()
        else:
            QMessageBox.information(
                self, "File Transfer",
                "This transfer has already finished, expired or been cancelled.",
            )
