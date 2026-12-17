"""Desktop file transfer inbox and outgoing transfer controls."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, Qt, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QProgressBar, QVBoxLayout, QWidget,
)


class FileTransferPage(QWidget):
    request_opened = Signal(object)

    def __init__(self, web_remote_page, parent=None):
        super().__init__(parent)
        self.remote = web_remote_page
        self._requests: dict[str, dict] = {}
        self.setObjectName("fileTransferPage")
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 16)
        root.setSpacing(12)
        hero = QFrame()
        hero.setObjectName("webHero")
        hero_layout = QVBoxLayout(hero)
        title = QLabel("File Transfer")
        title.setObjectName("webTitle")
        subtitle = QLabel("Review every request before a file is sent or saved.")
        subtitle.setObjectName("webMuted")
        hero_layout.addWidget(title)
        hero_layout.addWidget(subtitle)
        root.addWidget(hero)

        header = QHBoxLayout()
        header.addWidget(QLabel("Transfers and requests"))
        header.addStretch(1)
        self.send_button = QPushButton("Send file to mobile")
        self.send_button.clicked.connect(self._send_file)
        header.addWidget(self.send_button)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        header.addWidget(refresh)
        root.addLayout(header)

        self.requests = QListWidget()
        self.requests.setObjectName("transferRequests")
        root.addWidget(self.requests, 2)
        root.addWidget(QLabel("Recent transfers"))
        self.history = QListWidget()
        self.history.itemDoubleClicked.connect(self._open_history_item)
        root.addWidget(self.history, 1)
        root.addWidget(QLabel("Destination folder contents"))
        self.folder_files = QListWidget()
        self.folder_files.itemDoubleClicked.connect(self._open_folder_item)
        root.addWidget(self.folder_files, 1)
        self.note = QLabel(f"Received files are saved in {self.remote.web_server._downloads_directory()}.")
        self.note.setObjectName("webMuted")
        destination = QHBoxLayout()
        destination.addWidget(self.note, 1)
        choose = QPushButton("Choose destination")
        choose.clicked.connect(self._choose_destination)
        destination.addWidget(choose)
        root.addLayout(destination)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self.refresh()

    def _choose_destination(self):
        current = str(self.remote.web_server._downloads_directory())
        directory = QFileDialog.getExistingDirectory(self, "Choose received files folder", current)
        if directory and self.remote.web_server.set_transfer_destination(directory):
            self.note.setText(f"Received files are saved in {directory}.")
            self.refresh()

    def refresh(self):
        server = getattr(self.remote, "web_server", None)
        if server is None:
            return
        try:
            requests = server.pending_transfer_requests_snapshot()
            history = server.transfer_history_snapshot()
        except Exception:
            return
        self._requests = {str(item["request_id"]): item for item in requests}
        selected = self.requests.currentItem()
        selected_id = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        self.requests.clear()
        for item in reversed(requests):
            direction = "Phone → PC" if item.get("direction") == "mobile_to_pc" else "PC → Phone"
            size = self._size(item.get("size", 0))
            status = str(item.get("status", "waiting")).replace("_", " ").title()
            row = QListWidgetItem(f"{item.get('device_name', 'Mobile device')}  ·  {direction}\n{item.get('name', 'File')}  ·  {size}  ·  {status}")
            row.setData(Qt.ItemDataRole.UserRole, item.get("request_id"))
            self.requests.addItem(row)
            if item.get("request_id") == selected_id:
                self.requests.setCurrentItem(row)
            if item.get("status") == "waiting":
                actions = QWidget()
                actions_layout = QHBoxLayout(actions)
                actions_layout.setContentsMargins(8, 4, 8, 4)
                detail = QVBoxLayout()
                detail.addWidget(QLabel(f"{item.get('device_name', 'Mobile device')} · {direction}"))
                detail.addWidget(QLabel(f"{item.get('name', 'File')} · {size}"))
                actions_layout.addLayout(detail, 1)
                accept = QPushButton("Accept")
                decline = QPushButton("Decline")
                accept.clicked.connect(lambda _=False, rid=item["request_id"]: self._decide(rid, True))
                decline.clicked.connect(lambda _=False, rid=item["request_id"]: self._decide(rid, False))
                actions_layout.addWidget(accept)
                actions_layout.addWidget(decline)
                self.requests.setItemWidget(row, actions)
                row.setSizeHint(actions.sizeHint())
            elif item.get("status") == "transferring":
                progress = QProgressBar()
                total = max(1, int(item.get("size", 0)))
                progress.setRange(0, 1000)
                progress.setValue(min(1000, int(1000 * int(item.get("transferred", 0)) / total)))
                progress.setFormat(f"{self._size(item.get('transferred', 0))} / {self._size(total)}")
                self.requests.setItemWidget(row, progress)
        self.history.clear()
        for item in history:
            direction = "Received" if item.get("direction") == "mobile_to_pc" else "Sent"
            presence = "Available" if item.get("available") else "File no longer on this device"
            row = QListWidgetItem(f"{direction}  ·  {item.get('name', 'File')}  ·  {self._size(item.get('size', 0))}  ·  {presence}")
            row.setData(Qt.ItemDataRole.UserRole, item.get("location"))
            row.setData(Qt.ItemDataRole.UserRole + 1, bool(item.get("available")))
            self.history.addItem(row)
        self.folder_files.clear()
        destination = server._downloads_directory()
        try:
            for path in sorted(destination.iterdir(), key=lambda value: value.name.casefold()):
                if path.is_file() and not path.is_symlink() and not path.name.startswith("."):
                    row = QListWidgetItem(f"{path.name}  ·  {self._size(path.stat().st_size)}")
                    row.setData(Qt.ItemDataRole.UserRole, str(path))
                    self.folder_files.addItem(row)
        except OSError:
            self.folder_files.addItem("Destination folder is unavailable. Choose it again.")

    @staticmethod
    def _size(value):
        amount = max(0, int(value or 0))
        if amount < 1024:
            return f"{amount} B"
        if amount < 1024 * 1024:
            return f"{amount / 1024:.1f} KB"
        return f"{amount / (1024 * 1024):.1f} MB"

    def _open_history_item(self, item):
        if not item.data(Qt.ItemDataRole.UserRole + 1):
            QMessageBox.information(self, "File Transfer", "This file is no longer available on this device.")
            return
        self._open_location(item.data(Qt.ItemDataRole.UserRole))

    def _open_folder_item(self, item):
        self._open_location(item.data(Qt.ItemDataRole.UserRole))

    @staticmethod
    def _open_location(value):
        if value:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(value)))

    def _decide(self, request_id, accepted):
        if self.remote.web_server.resolve_transfer_request(request_id, accepted):
            self.request_opened.emit({"request_id": request_id, "status": "accepted" if accepted else "declined"})
            self.refresh()
        else:
            QMessageBox.warning(self, "File Transfer", "This request has expired or the device disconnected.")

    def open_request(self, request_id):
        for row in range(self.requests.count()):
            item = self.requests.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == request_id:
                self.requests.setCurrentItem(item)
                self.requests.scrollToItem(item)
                return

    def _send_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a file to send")
        if not path:
            return
        sessions = self.remote.web_server.sessions_snapshot()
        eligible = [item for item in sessions if item.get("stream_connected") and item.get("file_transfer_enabled")]
        if not eligible:
            QMessageBox.information(self, "File Transfer", "Connect a mobile device and enable File Transfer permission first.")
            return
        choices = [f"{item.get('name', 'Mobile device')} ({item.get('session_id', '')})" for item in eligible]
        from PySide6.QtWidgets import QInputDialog
        choice, ok = QInputDialog.getItem(self, "Send to mobile", "Choose a connected device:", choices, 0, False)
        if not ok:
            return
        index = choices.index(choice)
        request_id = self.remote.web_server.create_pc_transfer_request(eligible[index]["session_id"], Path(path))
        if request_id is None:
            QMessageBox.warning(self, "File Transfer", "Could not create the request. Check the device connection and permission.")
        else:
            self.refresh()
            self.open_request(request_id)
