"""Self-check: the videolock "hijack" dp (dp98) is exposed as an event only.

dp98 is a latching "Hijack Alarm" flag: the lock's MCU sets it to True when
the door is opened by a credential marked as hijack in the Tuya app and
never reports it back to False (the Tuya cloud keeps it False as well).
Nothing stores this state, so the dp must not create any state-holding
entity (binary sensor, generic switch) — every True report from MQTT is
emitted as an event instead.

Run: `python tests/test_hijack_event.py`
"""

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from homeassistant.const import Platform

from custom_components.xtend_tuya import button
from custom_components.xtend_tuya.binary_sensor import BINARY_SENSORS
from custom_components.xtend_tuya.const import XTDPCode
from custom_components.xtend_tuya.entity import XTEntity
from custom_components.xtend_tuya.event import (
    EVENTS,
    XTHijackBooleanEventWrapper,
)
from custom_components.xtend_tuya.ha_tuya_integration.tuya_integration_imports import (
    TuyaDPType,
)
from custom_components.xtend_tuya.switch import SWITCHES


class _FakeDPCodeInformation:
    def __init__(self, dpcode: str):
        self.dpcode = dpcode
        self.dpid = 1
        self.dptype = TuyaDPType.BOOLEAN
        self.read_write = True


class _FakeDevice:
    category = "videolock"

    def __init__(self, status: dict):
        self.status = status
        self._information = {
            dpcode: _FakeDPCodeInformation(dpcode) for dpcode in status
        }

    def get_preference(self, key, default=None):
        return default

    def get_dpcode_information(self, dpcode=None):
        return self._information.get(dpcode)


class _FakeBooleanTypeInformation:
    def __init__(self, dpcode: str):
        self.dpcode = dpcode

    def read_device_value(self, device):
        return device.status.get(self.dpcode)


def _videolock_hijack_descriptions():
    return [
        description
        for description in EVENTS.get("videolock", ())
        if description.key == XTDPCode.HIJACK
    ]


def test_videolock_exposes_hijack_as_event():
    descriptions = _videolock_hijack_descriptions()
    assert len(descriptions) == 1
    description = descriptions[0]
    assert description.translation_key == "hijack_alarm"
    assert description.wrapper_class is XTHijackBooleanEventWrapper


def test_videolock_keeps_cross_category_events():
    keys = {str(description.key) for description in EVENTS["videolock"]}
    assert XTDPCode.ALARM_REMINDER in keys
    assert XTDPCode.DOORBELL in keys


def test_other_lock_categories_have_no_hijack_event():
    for category in ("jtmspro", "jtmsbh"):
        keys = {str(description.key) for description in EVENTS.get(category, ())}
        assert XTDPCode.HIJACK not in keys


def test_hijack_has_no_binary_sensor_or_reset_button():
    assert XTDPCode.HIJACK not in {
        str(description.key) for description in BINARY_SENSORS["videolock"]
    }
    assert XTDPCode.HIJACK not in {
        str(description.key) for description in SWITCHES["videolock"]
    }
    assert button.BUTTONS["videolock"] == button.BUTTONS["jtmspro"]


def test_wrapper_fires_only_on_true():
    wrapper = XTHijackBooleanEventWrapper(
        "hijack", _FakeBooleanTypeInformation("hijack")
    )
    result = wrapper.read_device_status(
        SimpleNamespace(status={"hijack": True})
    )
    assert result is not None
    assert result[0] == "hijack"
    assert result[1]["value"] is True
    assert "changed_time" in result[1]
    assert (
        wrapper.read_device_status(SimpleNamespace(status={"hijack": False}))
        is None
    )
    assert wrapper.read_device_status(SimpleNamespace(status={})) is None


def test_hijack_not_offered_as_generic_switch():
    device = _FakeDevice({"hijack": True, "automatic_lock": False})
    dp_codes = XTEntity.filter_generic_dpcodes(
        device, Platform.SWITCH, (BINARY_SENSORS, EVENTS)
    )
    assert "automatic_lock" in dp_codes
    assert "hijack" not in dp_codes


def test_other_lock_categories_keep_generic_switch():
    class _JTMSDevice(_FakeDevice):
        category = "jtmspro"

    device = _JTMSDevice({"hijack": True})
    dp_codes = XTEntity.filter_generic_dpcodes(
        device, Platform.SWITCH, (BINARY_SENSORS, EVENTS)
    )
    assert "hijack" in dp_codes


def test_none_exclusion_keeps_everything():
    device = _FakeDevice({"hijack": True, "automatic_lock": False})
    dp_codes = XTEntity.filter_generic_dpcodes(device, Platform.SWITCH, None)
    assert "hijack" in dp_codes
    assert "automatic_lock" in dp_codes


if __name__ == "__main__":
    test_videolock_exposes_hijack_as_event()
    test_videolock_keeps_cross_category_events()
    test_other_lock_categories_have_no_hijack_event()
    test_hijack_has_no_binary_sensor_or_reset_button()
    test_wrapper_fires_only_on_true()
    test_hijack_not_offered_as_generic_switch()
    test_other_lock_categories_keep_generic_switch()
    test_none_exclusion_keeps_everything()
    print("ok")
