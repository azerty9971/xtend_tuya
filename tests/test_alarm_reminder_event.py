"""Self-check: the videolock "alarm_reminder" dp (dp59) maps integer alarm
codes to distinct, translatable events.

dp59 reports an integer code per alarm condition instead of a fixed event
type:
  13 = suspicious presence
  4119 = door left open (door-open sensor warning)
Unknown codes fall back to a generic "alarm_reminder" event so they are never
silently dropped (the raw code stays in the value attribute).

Run: `python tests/test_alarm_reminder_event.py`
"""

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from custom_components.xtend_tuya.const import XTDPCode
from custom_components.xtend_tuya.event import (
    EVENTS,
    XTAlarmReminderEventWrapper,
)


class _FakeIntegerTypeInformation:
    """Mimic IntegerTypeInformation (scale=0) used by the integer wrapper."""

    def __init__(self, dpcode: str):
        self.dpcode = dpcode
        self.unit = None
        self.min = 0
        self.max = 10000
        self.step = 1
        self.scale = 0

    def scale_value(self, value):
        return value / (10**self.scale)

    def read_device_value(self, device):
        raw = device.status.get(self.dpcode)
        if raw is None:
            return None
        return self.scale_value(raw)


def _wrapper():
    return XTAlarmReminderEventWrapper(
        XTDPCode.ALARM_REMINDER,
        _FakeIntegerTypeInformation(XTDPCode.ALARM_REMINDER),
    )


def test_videolock_alarm_reminder_uses_mapping_wrapper():
    descriptions = [
        description
        for description in EVENTS.get("videolock", ())
        if description.key == XTDPCode.ALARM_REMINDER
    ]
    assert len(descriptions) == 1
    assert descriptions[0].translation_key == "lockout_alarm"
    assert descriptions[0].wrapper_class is XTAlarmReminderEventWrapper


def test_options_list_all_event_types():
    assert _wrapper().options == [
        "suspicious_presence",
        "door_open",
        "alarm_reminder",
    ]


def test_known_codes_map_to_distinct_events():
    wrapper = _wrapper()
    result = wrapper.read_device_status(
        SimpleNamespace(status={"alarm_reminder": 13})
    )
    assert result is not None
    assert result[0] == "suspicious_presence"
    assert result[1]["value"] == 13
    assert "changed_time" in result[1]

    result = wrapper.read_device_status(
        SimpleNamespace(status={"alarm_reminder": 4119})
    )
    assert result is not None
    assert result[0] == "door_open"
    assert result[1]["value"] == 4119


def test_unknown_code_falls_back_to_generic_event():
    result = _wrapper().read_device_status(
        SimpleNamespace(status={"alarm_reminder": 4200})
    )
    assert result is not None
    assert result[0] == "alarm_reminder"
    assert result[1]["value"] == 4200


def test_missing_value_returns_none():
    assert _wrapper().read_device_status(SimpleNamespace(status={})) is None


if __name__ == "__main__":
    test_videolock_alarm_reminder_uses_mapping_wrapper()
    test_options_list_all_event_types()
    test_known_codes_map_to_distinct_events()
    test_unknown_code_falls_back_to_generic_event()
    test_missing_value_returns_none()
    print("ok")
