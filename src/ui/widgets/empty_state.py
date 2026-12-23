from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

SEARCHING = (
    "Still looking on this network. Lights on another network, "
    "such as IoT or guest, can be added by IP address."
)
DISCOVERY_OFF = (
    "Automatic discovery is off. Turn it on in Settings, "
    "or add a light by its IP address."
)


class EmptyState(QWidget):
    """Shown instead of a blank window while there are no lights."""

    add_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 8, 24, 8)
        layout.setSpacing(10)
        title = QLabel("No lights found yet")
        title.setObjectName("emptyTitle")
        self.body = QLabel(SEARCHING)
        self.body.setObjectName("emptyBody")
        self.add_button = QPushButton("Add a light by IP")
        # Styled here: the device container's own stylesheet outranks the app theme.
        self.add_button.setStyleSheet(
            """
            QPushButton {
                background-color: #00E5FF;
                border: 1px solid #00C4E5;
                border-radius: 4px;
                color: #000000;
                font-size: 13px;
                font-weight: bold;
                padding: 7px 14px;
            }
            QPushButton:hover { background-color: #00D4FF; }
            """
        )
        self.add_button.clicked.connect(self.add_requested)
        hint = QLabel("Just reset a light? Set up its Wi-Fi in the Elgato app first.")
        hint.setObjectName("emptyHint")
        layout.addStretch()
        for label in (title, self.body):
            label.setAlignment(Qt.AlignCenter)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addWidget(self.add_button, 0, Qt.AlignHCenter)
        hint.setAlignment(Qt.AlignCenter)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch()

    def set_discovery_enabled(self, enabled: bool) -> None:
        self.body.setText(SEARCHING if enabled else DISCOVERY_OFF)
