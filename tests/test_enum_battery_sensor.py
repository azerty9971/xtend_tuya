"""Self-check for an Enum "battery" DP (issue #1188).

The WellToBe WB S36D pet feeder (product_id qqzpxhisd6zs8zyq) reports
"battery" (dpId 103) as an Enum with range ["empty", "low", "high", "full"].
The cross-category XTDPCode.BATTERY description is a numeric battery sensor
(device class battery, state class measurement, unit %), so Home Assistant
refused the "empty" state and the entity stayed unavailable.

Needs Home Assistant (with the tuya requirements) installed.

Run: `python tests/test_enum_battery_sensor.py`
"""

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from homeassistant.components.sensor import (  # noqa: E402
    SensorDeviceClass,
    SensorStateClass,
)

from custom_components.xtend_tuya.const import XTDPCode  # noqa: E402
from custom_components.xtend_tuya.multi_manager.shared.shared_classes import (  # noqa: E402
    TuyaDPType,
    XTDevice,
    XTDeviceStatusRange,
)
from custom_components.xtend_tuya.sensor import (  # noqa: E402
    BATTERY_SENSORS,
    XTSensorEntity,
    xt_get_default_definition,
)

# DP definition from the issue (pet feeder, dpId 103).
BATTERY_RANGE = '{"range": ["empty", "low", "high", "full"]}'


class _StubManager(SimpleNamespace):
    """Just enough of MultiManager for the sensor constructor."""

    def execute_device_entity_function(self, *args, **kwargs):
        pass

    def get_general_property(self, _name, default=None):
        return default

    def set_general_property(self, *args, **kwargs):
        pass


def _make_feeder(battery, battery_type=TuyaDPType.ENUM, values=BATTERY_RANGE):
    device = XTDevice()
    device.id = "bf_feeder_test"
    device.name = "Pet feeder"
    device.category = "cwwsq"
    device.product_id = "qqzpxhisd6zs8zyq"
    device.online = True
    device.status = {"battery": battery}
    device.status_range = {
        "battery": XTDeviceStatusRange(
            code="battery", type=battery_type, values=values, dp_id=103
        )
    }
    device.local_strategy = {
        103: {
            "status_code": "battery",
            "config_item": {"valueType": battery_type, "valueDesc": values},
        }
    }
    return device


def _make_battery_entity(device):
    description = next(d for d in BATTERY_SENSORS if d.key == XTDPCode.BATTERY)
    manager = _StubManager()
    definition = xt_get_default_definition(device, description, manager)
    assert definition is not None
    entity = XTSensorEntity.get_entity_instance(
        description, device, manager, definition, {}
    )
    entity.entity_id = "sensor.pet_feeder_battery"
    # Minimal platform data (no unit translations) so entity.state can run.
    entity.platform_data = SimpleNamespace(
        platform_name="xtend_tuya",
        domain="sensor",
        default_language_platform_translations={},
    )
    return entity


def test_enum_battery_becomes_enum_sensor():
    entity = _make_battery_entity(_make_feeder("empty"))
    assert entity.device_class == SensorDeviceClass.ENUM
    assert entity.options == ["empty", "low", "high", "full"]
    assert entity.state_class is None
    assert entity.native_unit_of_measurement is None
    # Home Assistant raised ValueError here before the fix.
    assert entity.state == "empty"


def test_integer_battery_stays_percentage():
    device = _make_feeder(
        87,
        battery_type=TuyaDPType.INTEGER,
        values='{"min": 0, "max": 100, "scale": 0, "step": 1, "unit": "%"}',
    )
    entity = _make_battery_entity(device)
    assert entity.device_class == SensorDeviceClass.BATTERY
    assert entity.state_class == SensorStateClass.MEASUREMENT
    assert entity.native_unit_of_measurement == "%"
    assert entity.state == 87


if __name__ == "__main__":
    test_enum_battery_becomes_enum_sensor()
    test_integer_battery_stays_percentage()
    print("ok")
