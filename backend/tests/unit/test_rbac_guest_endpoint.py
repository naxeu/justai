"""A recognised person never raises a guest endpoint to control permissions."""

from __future__ import annotations

from justai_sdk.permissions import Permission

from justai.auth.rbac import conversation_permissions


def test_recognised_resident_at_a_guest_endpoint_cannot_control_devices() -> None:
    perms = conversation_permissions("guest", "resident")
    for p in (Permission.DEVICES_CONTROL, Permission.AUTOMATION_MANAGE, Permission.TOOLS_DEVELOP,
              Permission.BIOMETRIC_ENROLL, Permission.CAMERA_PTZ):
        assert p not in perms
    assert Permission.MEMORY_READ in perms  # personalisation still works


def test_resident_endpoints_and_recognition_elsewhere_are_unchanged() -> None:
    assert Permission.DEVICES_CONTROL in conversation_permissions("resident", None)
    assert Permission.DEVICES_CONTROL in conversation_permissions("resident", "resident")
    assert Permission.DEVICES_CONTROL not in conversation_permissions("guest", None)
    assert Permission.SYSTEM_MANAGE not in conversation_permissions("guest", "admin")
