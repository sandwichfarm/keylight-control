from __future__ import annotations

import asyncio
import ipaddress
from typing import Optional

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QVBoxLayout

from core.service import KeyLightService, LightInfo, LightRefused, NotALight, ProbeError

HINT = "For lights on another network. Lights on this network appear by themselves."
HINT_CHANGE = "Enter the light's new address."
CHECKING = "Contacting the light…"
INVALID = "That isn't an IP address. It should look like 192.168.1.50."
NO_REPLY = (
    "Nothing answered at this address. Check the IP, and that your router "
    "lets this computer reach port 9123."
)
REFUSED = (
    "The light is there but dropped the connection. Wait a minute and try "
    "again, then check your router's rules for this network."
)
NOT_A_LIGHT = "Something answered at this address, but it isn't a Key Light."


class AddLightDialog(QDialog):
    """Asks for an IP address and only accepts once a light has answered there.

    ``validate`` receives the LightInfo and may return an error message to keep
    the dialog open (for example when the light is already in the list).
    """

    def __init__(self, service: KeyLightService, parent=None, ip: str = "", validate=None):
        super().__init__(parent)
        self.service = service
        self.info: Optional[LightInfo] = None
        self._validate = validate
        self._task: Optional[asyncio.Task] = None
        self._action_text = "Save" if ip else "Add"
        self.setWindowTitle("Change IP address" if ip else "Add a light by IP")
        self.setModal(True)
        self.setFixedWidth(360)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        label = QLabel("IP address")
        self.ip_input = QLineEdit(ip)
        self.ip_input.setPlaceholderText("For example 192.168.1.50")
        self.ip_input.selectAll()
        label.setBuddy(self.ip_input)
        self.message = QLabel(HINT_CHANGE if ip else HINT)
        self.message.setObjectName("message")
        self.message.setWordWrap(True)
        self.message.setMinimumHeight(52)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.add_button = buttons.button(QDialogButtonBox.Ok)
        self.add_button.setText(self._action_text)
        for button in buttons.buttons():
            button.setIcon(QIcon())
        buttons.accepted.connect(self.check)
        buttons.rejected.connect(self.reject)

        for widget in (label, self.ip_input, self.message, buttons):
            layout.addWidget(widget)

        self.ip_input.textChanged.connect(self._on_text_changed)
        self.finished.connect(self._cancel_check)
        self.setStyleSheet(
            """
            QDialog, QLabel { background-color: #2a2a2a; color: #ffffff; }
            QLabel { font-size: 13px; }
            QLabel#message { color: #bdbdbd; }
            QLabel#message[error="true"] { color: #ffb27d; }
            QLineEdit {
                background-color: #3a3a3a;
                border: 2px solid #555555;
                border-radius: 4px;
                padding: 8px;
                color: #ffffff;
                font-size: 14px;
            }
            QLineEdit:focus { border: 2px solid #00E5FF; }
            QLineEdit[error="true"] { border: 2px solid #ff8a5c; }
            QPushButton {
                background-color: #3a3a3a;
                border: 1px solid #666666;
                border-radius: 4px;
                padding: 6px 12px;
                color: #ffffff;
                min-width: 60px;
            }
            QPushButton:hover { background-color: #4a4a4a; }
            QPushButton:default { background-color: #00E5FF; color: #000000; font-weight: bold; }
            QPushButton:disabled { background-color: #333333; border-color: #4a4a4a; color: #a6a6a6; }
            """
        )
        self._on_text_changed()
        self.ip_input.setFocus()

    def _show_message(self, text: str, error: bool = False) -> None:
        self.message.setText(text)
        for widget in (self.message, self.ip_input):
            widget.setProperty("error", error)
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def _on_text_changed(self) -> None:
        self.add_button.setEnabled(bool(self.ip_input.text().strip()))
        self.add_button.setText(self._action_text)

    def check(self) -> None:
        """Validate the address, then ask the light to identify itself."""
        if self._task is not None:
            return
        try:
            ip = str(ipaddress.IPv4Address(self.ip_input.text().strip()))
        except ValueError:
            self._show_message(INVALID, error=True)
            return
        self.ip_input.setReadOnly(True)
        self.add_button.setEnabled(False)
        self.add_button.setText("Checking…")
        self._show_message(CHECKING)
        self._task = asyncio.create_task(self._check(ip))

    async def _check(self, ip: str) -> None:
        error = None
        info = None
        try:
            info = await self.service.probe(ip)
            error = self._validate(info) if self._validate else None
        except LightRefused:
            error = REFUSED
        except NotALight:
            error = NOT_A_LIGHT
        except ProbeError:
            error = NO_REPLY
        self._task = None
        if error is None:
            self.info = info
            # Leave the asyncio callback before signals open or close windows.
            QTimer.singleShot(0, self.accept)
            return
        self.ip_input.setReadOnly(False)
        self.add_button.setEnabled(True)
        self.add_button.setText("Try again")
        self._show_message(error, error=True)
        self.ip_input.setFocus()

    def _cancel_check(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None
