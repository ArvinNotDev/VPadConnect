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


def test_post_notifications_uses_a_native_runtime_permission_result():
    root = Path(__file__).resolve().parents[1]
    manifest = root / "mobile_app" / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
    assert "android.permission.POST_NOTIFICATIONS" in manifest.read_text(encoding="utf-8")

    activity = (
        root
        / "mobile_app"
        / "android"
        / "app"
        / "src"
        / "main"
        / "kotlin"
        / "com"
        / "arvinnotdev"
        / "vpadconnect_mobile"
        / "MainActivity.kt"
    ).read_text(encoding="utf-8")

    assert '"requestPostNotificationsPermission"' in activity
    assert "requestPermissions(" in activity
    assert "override fun onRequestPermissionsResult(" in activity
    assert "pendingResult?.success(granted)" in activity
    assert "hasPostNotificationsPermission()" in activity

