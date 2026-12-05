"""Dedicated HidHide feature page for the Windows desktop application."""

from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


class HidHidePage(QWidget):
    """Explain HidHide and host the existing single-instance visibility manager."""

    def __init__(self, controls: QWidget, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("hidhidePage")
        self.controls = controls

        shell = QVBoxLayout(self)
        shell.setContentsMargins(10, 8, 10, 8)
        shell.setSpacing(0)

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("hidhidePageScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget()
        content.setObjectName("hidhidePageContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(4, 4, 4, 10)
        layout.setSpacing(12)

        hero = QFrame()
        hero.setObjectName("hidhideHero")
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(18, 15, 18, 15)
        hero_layout.setSpacing(7)

        identity = QHBoxLayout()
        identity.setSpacing(12)
        self.title = QLabel("HidHide")
        self.title.setObjectName("hidhidePageTitle")
        identity.addWidget(self.title)
        identity.addStretch(1)
        self.optional_badge = QLabel("OPTIONAL WINDOWS DRIVER")
        self.optional_badge.setObjectName("hidhideOptionalBadge")
        identity.addWidget(self.optional_badge)
        hero_layout.addLayout(identity)

        self.subtitle = QLabel(
            "HidHide is optional, and VPadConnect works without it. When installed, "
            "HidHide can hide supported physical controllers from games and other "
            "applications while VPadConnect continues to receive their input."
        )
        self.subtitle.setObjectName("hidhidePageSubtitle")
        self.subtitle.setWordWrap(True)
        hero_layout.addWidget(self.subtitle)
        layout.addWidget(hero)

        info_grid = QGridLayout()
        info_grid.setHorizontalSpacing(12)
        info_grid.setVerticalSpacing(12)
        info_grid.addWidget(
            self._info_card(
                "Avoid duplicate input",
                "When a game sees both the physical controller and the virtual Xbox "
                "controller, it may process the same input twice. HidHide can hide "
                "the physical device from other applications.",
            ),
            0, 0,
        )
        info_grid.addWidget(
            self._info_card(
                "VPadConnect stays allowed",
                "VPadConnect is added to HidHide's application whitelist so it can "
                "continue reading a supported controller while other apps cannot see it.",
            ),
            0, 1,
        )
        info_grid.addWidget(
            self._info_card(
                "Separate from virtual output",
                "HidHide only controls device visibility. It does not create an Xbox "
                "controller or replace ViGEmBus.",
            ),
            1, 0, 1, 2,
        )
        info_grid.setColumnStretch(0, 1)
        info_grid.setColumnStretch(1, 1)
        layout.addLayout(info_grid)

        warning = QFrame()
        warning.setObjectName("hidhideWarning")
        warning_layout = QVBoxLayout(warning)
        warning_layout.setContentsMargins(15, 12, 15, 12)
        warning_layout.setSpacing(4)
        self.warning_title = QLabel("Before you hide a device")
        self.warning_title.setObjectName("hidhideWarningTitle")
        warning_layout.addWidget(self.warning_title)
        self.warning_body = QLabel(
            "Hiding a controller can make it unavailable to games and other applications. "
            "Start with one device and use Unhide to restore visibility. Unhide All removes "
            "rules only for currently connected supported controllers."
        )
        self.warning_body.setObjectName("hidhideWarningBody")
        self.warning_body.setWordWrap(True)
        warning_layout.addWidget(self.warning_body)
        layout.addWidget(warning)

        section_header = QVBoxLayout()
        section_header.setSpacing(3)
        self.section_title = QLabel("Device visibility")
        self.section_title.setObjectName("hidhideSectionTitle")
        section_header.addWidget(self.section_title)
        self.section_description = QLabel(
            "Check HidHide, then manage visibility for supported connected controllers."
        )
        self.section_description.setObjectName("hidhideSectionDescription")
        self.section_description.setWordWrap(True)
        section_header.addWidget(self.section_description)
        layout.addLayout(section_header)

        # ControllerEmulation retains ownership of the manager and cleanup lifecycle.
        if hasattr(self.controls, "set_expanded"):
            self.controls.set_expanded(True)
        layout.addWidget(self.controls)

        self.detection_note = QLabel(
            "Detection checks the HidHide command-line interface and its cloak setting. "
            "A separate Windows service-health indicator is not available."
        )
        self.detection_note.setObjectName("hidhideDetectionNote")
        self.detection_note.setWordWrap(True)
        layout.addWidget(self.detection_note)

        self.scroll.setWidget(content)
        shell.addWidget(self.scroll)

    @staticmethod
    def _info_card(title: str, body: str) -> QFrame:
        card = QFrame()
        card.setObjectName("hidhideInfoCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(15, 13, 15, 13)
        card_layout.setSpacing(6)

        heading = QLabel(title)
        heading.setObjectName("hidhideInfoTitle")
        card_layout.addWidget(heading)

        description = QLabel(body)
        description.setObjectName("hidhideInfoBody")
        description.setWordWrap(True)
        card_layout.addWidget(description)
        return card

    def apply_language(self, language: str) -> None:
        """Forward language changes to the existing HidHide controls."""
        apply_language = getattr(self.controls, "apply_language", None)
        if callable(apply_language):
            apply_language(language)
