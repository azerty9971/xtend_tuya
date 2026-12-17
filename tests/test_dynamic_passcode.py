"""Self-check for the smart lock dynamic passcode.

The passcode must only come from the Tuya cloud: a locally derived code would
not open the lock. The code is a door credential, so it must never be logged.

Needs Home Assistant (with the tuya requirements) installed.

Run: `python tests/test_dynamic_passcode.py`
"""

import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from custom_components.xtend_tuya.const import LOGGER  # noqa: E402
from custom_components.xtend_tuya.multi_manager.managers.tuya_iot.xt_tuya_iot_manager import (  # noqa: E402
    XTIOTDeviceManager,
)

PASSCODE = "48151623"


class _StubDevice:
    id = "lock-1"
    local_key = "local-key"
    status: dict = {}


class _StubApi:
    def __init__(self, responses: dict):
        self.responses = responses

    def get(self, endpoint: str):
        return self.responses.get(endpoint.split("?")[0], {"success": False, "code": 1106})


class _StubManager:
    _PASSCODE_RESULT_KEYS = XTIOTDeviceManager._PASSCODE_RESULT_KEYS
    _redact_passcode_response = XTIOTDeviceManager._redact_passcode_response

    def __init__(self, api: _StubApi):
        self.api = api

    def get_door_lock_password_ticket(self, device, api):
        return None


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def _fetch(responses: dict):
    capture = _Capture()
    previous_level = LOGGER.level
    LOGGER.addHandler(capture)
    LOGGER.setLevel(logging.DEBUG)
    try:
        manager = _StubManager(_StubApi(responses))
        result = XTIOTDeviceManager.get_dynamic_password(manager, _StubDevice())
    finally:
        LOGGER.removeHandler(capture)
        LOGGER.setLevel(previous_level)
    return result, capture.messages


def test_cloud_passcode_is_returned_but_never_logged():
    endpoint = f"/v1.0/devices/{_StubDevice.id}/door-lock/dynamic-password"
    result, messages = _fetch(
        {endpoint: {"success": True, "result": {"dynamic_password": PASSCODE, "expire_time": 300}}}
    )
    assert result is not None
    assert result["dynamic_password"] == PASSCODE
    assert messages
    assert not any(PASSCODE in message for message in messages)
    assert any("expire_time" in message for message in messages)


def test_cloud_failure_returns_no_locally_derived_passcode():
    result, messages = _fetch({})
    assert result is None
    assert any("Failed to obtain passcode" in message for message in messages)


def test_redaction_masks_scalar_results():
    redacted = XTIOTDeviceManager._redact_passcode_response({"success": True, "result": PASSCODE})
    assert redacted == {"success": True, "result": "***"}


if __name__ == "__main__":
    test_cloud_passcode_is_returned_but_never_logged()
    test_cloud_failure_returns_no_locally_derived_passcode()
    test_redaction_masks_scalar_results()
    print("ok")
