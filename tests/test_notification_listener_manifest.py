from pathlib import Path
import xml.etree.ElementTree as ET


ANDROID = "{http://schemas.android.com/apk/res/android}"


def test_notification_listener_is_registered_as_a_system_bound_service():
    manifest = (
        Path(__file__).resolve().parents[1]
        / "mobile_app"
        / "android"
        / "app"
        / "src"
        / "main"
        / "AndroidManifest.xml"
    )
    root = ET.parse(manifest).getroot()
    services = [
        item
        for item in root.findall("./application/service")
        if item.get(ANDROID + "name") == ".VPadNotificationListenerService"
    ]

    assert len(services) == 1
    service = services[0]
    assert service.get(ANDROID + "permission") == (
        "android.permission.BIND_NOTIFICATION_LISTENER_SERVICE"
    )
    assert service.get(ANDROID + "exported") == "false"
    actions = {
        action.get(ANDROID + "name")
        for action in service.findall("./intent-filter/action")
    }
    assert "android.service.notification.NotificationListenerService" in actions
