"""A device known to several sources must keep ONE status dict.

Reproduces "select keeps the old value after the device reports a new one":
a device that exists in the regular Tuya integration, in the Tuya Sharing
account and in the Tuya IoT account ends up as three XTDevice objects. Entities
read the master device, MQTT reports are written to the Tuya Sharing device.
Both must point to the very same status / status_range / function /
local_strategy objects after MultiManager.mm_update_device_cache().

Device description taken from a real "kfj" coffee machine (product
ug01cfabpr4w3p0y): four standard DPs exposed by Tuya Sharing, the rest (drink
selection, auto shut-off timer, ...) only known through the IoT thing model.

Standalone: run with an env that has homeassistant installed:
  python tests/test_multi_source_status_link.py
"""

import asyncio
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

try:
    from tuya_sharing import CustomerDevice
    from tuya_sharing.device import DeviceFunction, DeviceStatusRange
    from custom_components.xtend_tuya.const import XTDeviceSourcePriority
    from custom_components.xtend_tuya.multi_manager.multi_manager import MultiManager
    from custom_components.xtend_tuya.multi_manager.shared.shared_classes import (
        XTDevice,
        XTDeviceFunction,
        XTDeviceMap,
        XTDeviceStatusRange,
    )
    from custom_components.xtend_tuya.multi_manager.shared.merging_manager import (
        XTMergingManager,
    )
    from custom_components.xtend_tuya.multi_manager.managers.tuya_sharing.xt_tuya_sharing_manager import (
        XTSharingDeviceManager,
    )
    from custom_components.xtend_tuya.multi_manager.managers.tuya_iot.xt_tuya_iot_manager import (
        XTIOTDeviceManager,
    )
except ImportError as exc:
    print(f"SKIP: needs an env with homeassistant installed ({exc})")
    sys.exit(0)

DEVICE_ID = "bf00000000000000coffee"
PRODUCT_ID = "ug01cfabpr4w3p0y"

WORK_STATES = [
    "standby",
    "power_save",
    "warm_up",
    "brewing",
    "auto_clean",
    "empty_device",
    "descaling",
    "reset",
]
DRINKS = [
    "Espresso",
    "Americano",
    "Lungo",
    "CaffeLatte",
    "LatteMacchiato",
    "Ristretto",
    "Doppio",
]
ASO = ["10Minutes", "20Minutes", "30Minutes", "1hour", "24hours"]
FAULTS = ["heating_fault", "ntc_fault", "blocking"]

# What Tuya Sharing knows: the standard instruction set only.
SHARING_FUNCTIONS = [
    {"code": "switch", "type": "Boolean", "values": "{}"},
    {"code": "start", "type": "Boolean", "values": "{}"},
]
SHARING_STATUS_RANGE = [
    {"code": "switch", "type": "Boolean", "values": "{}"},
    {"code": "start", "type": "Boolean", "values": "{}"},
    {"code": "work_state", "type": "Enum", "values": json.dumps({"range": WORK_STATES})},
    {"code": "fault", "type": "Bitmap", "values": json.dumps({"label": FAULTS})},
]
SHARING_STATUS = {"switch": True, "start": False, "work_state": "standby", "fault": 0}

# What the IoT thing model knows: every DP of the product.
IOT_MODEL_PROPERTIES = [
    (1, "switch", "rw", {"type": "bool"}),
    (2, "start", "rw", {"type": "bool"}),
    (3, "work_state", "ro", {"type": "enum", "range": WORK_STATES}),
    (4, "fault", "ro", {"type": "bitmap", "label": FAULTS}),
    (6, "drink_set", "rw", {"type": "enum", "range": DRINKS}),
    (105, "aso_timer", "rw", {"type": "enum", "range": ASO}),
    (114, "double", "rw", {"type": "bool"}),
]
IOT_SHADOW = {
    "switch": True,
    "start": False,
    "work_state": "standby",
    "fault": 0,
    "drink_set": "LatteMacchiato",
    "aso_timer": "24hours",
    "double": True,
}


def sharing_local_strategy() -> dict:
    """Same shape as XTSharingDeviceRepository._update_device_strategy_info_mod."""
    strategy = {}
    for dp_id, status in enumerate(SHARING_STATUS_RANGE, start=1):
        strategy[dp_id] = {
            "value_convert": "default",
            "status_code": status["code"],
            "config_item": {
                "statusFormat": json.dumps({status["code"]: "$"}),
                "valueDesc": status["values"],
                "valueType": status["type"],
                "enumMappingMap": {},
                "pid": PRODUCT_ID,
            },
            "status_code_alias": [],
        }
    return strategy


def base_fields(name: str = "Coffee Machine") -> dict:
    return {
        "id": DEVICE_ID,
        "name": name,
        "local_key": "",
        "category": "kfj",
        "product_id": PRODUCT_ID,
        "product_name": "Full-Auto Espresso Machine",
        "sub": False,
        "uuid": "uuid",
        "asset_id": "",
        "online": True,
        "icon": "",
        "ip": "",
        "time_zone": "+02:00",
        "active_time": 1,
        "create_time": 1,
        "update_time": 1,
    }


def make_regular_tuya_device() -> CustomerDevice:
    """Device object owned by the regular Tuya integration."""
    device = CustomerDevice(**base_fields())
    device.status = dict(SHARING_STATUS)
    device.function = {f["code"]: DeviceFunction(**f) for f in SHARING_FUNCTIONS}
    device.status_range = {
        s["code"]: DeviceStatusRange(**s) for s in SHARING_STATUS_RANGE
    }
    device.local_strategy = sharing_local_strategy()
    device.support_local = True
    device.set_up = True
    return device


def make_sharing_device() -> CustomerDevice:
    """Device object as built by XTSharingDeviceRepository._query_devices."""
    device = CustomerDevice(**base_fields())
    device.status = dict(SHARING_STATUS)
    device.function = {
        f["code"]: XTDeviceFunction.from_compatible_function(DeviceFunction(**f))
        for f in SHARING_FUNCTIONS
    }
    device.status_range = {
        s["code"]: XTDeviceStatusRange.from_compatible_status_range(
            DeviceStatusRange(**s)
        )
        for s in SHARING_STATUS_RANGE
    }
    device.local_strategy = sharing_local_strategy()
    device.support_local = True
    device.set_up = True
    return device


class FakeIOTApi:
    """Answers the two OpenAPI calls made by get_open_api_device."""

    def get(self, path: str, *args, **kwargs) -> dict:
        if path.endswith("/shadow/properties"):
            properties = [
                {
                    "code": code,
                    "dp_id": dp_id,
                    "type": type_spec["type"],
                    "value": IOT_SHADOW[code],
                }
                for dp_id, code, _, type_spec in IOT_MODEL_PROPERTIES
            ]
            return {"success": True, "result": {"properties": properties}}
        if path.endswith("/model"):
            model = {
                "services": [
                    {
                        "properties": [
                            {
                                "abilityId": dp_id,
                                "code": code,
                                "accessMode": access_mode,
                                "typeSpec": dict(type_spec),
                            }
                            for dp_id, code, access_mode, type_spec in IOT_MODEL_PROPERTIES
                        ]
                    }
                ]
            }
            return {"success": True, "result": {"model": json.dumps(model)}}
        raise AssertionError(f"unexpected OpenAPI call {path}")


def make_iot_device(multi_manager: MultiManager) -> XTDevice:
    """Device object as built by XTIOTDeviceManager.update_device_function_cache."""
    device = XTDevice(**base_fields())
    device.source = "IOT update_device_list_in_smart_home_mod"
    device.status = dict(SHARING_STATUS)
    device.function = {f["code"]: DeviceFunction(**f) for f in SHARING_FUNCTIONS}
    device.status_range = {
        s["code"]: DeviceStatusRange(**s) for s in SHARING_STATUS_RANGE
    }
    iot_manager = XTIOTDeviceManager.__new__(XTIOTDeviceManager)
    iot_manager.api = FakeIOTApi()
    iot_manager.multi_manager = multi_manager
    device_open_api = iot_manager.get_open_api_device(device)
    XTMergingManager.merge_devices(device, device_open_api, multi_manager)
    return device


class FakeAccount:
    """Just enough of XTDeviceManagerInterface for mm_update_device_cache."""

    def __init__(self, type_name: str, device_maps: list[XTDeviceMap]) -> None:
        self.type_name = type_name
        self.device_maps = device_maps

    def get_type_name(self) -> str:
        return self.type_name

    async def update_device_cache(self) -> None:
        return None

    def get_available_device_maps(self) -> list[XTDeviceMap]:
        return self.device_maps

    def convert_to_xt_device(self, device, device_source_priority=None) -> XTDevice:
        return XTDevice.from_compatible_device(
            device, device_source_priority=device_source_priority
        )

    def on_message(self, msg: dict) -> None:
        return None


class RecordingListener:
    """Stands in for MultiDeviceListener.update_device.

    Like the real listener it first lets the Tuya Sharing account copy the
    statuses to the regular Tuya device (on_update_device), then records what
    would be dispatched to the entities.
    """

    def __init__(self, sharing_manager: XTSharingDeviceManager) -> None:
        self.sharing_manager = sharing_manager
        self.updates: list[tuple[XTDevice, list[str] | None]] = []

    def update_device(self, device, updated_status_properties=None, dp_timestamps=None):
        self.sharing_manager.copy_statuses_to_tuya(device)
        self.updates.append((device, updated_status_properties))


def build(with_iot: bool, iot_first: bool = False):
    XTDeviceMap.clear_master_device_map()
    hass = MagicMock()
    config_entry = MagicMock()
    config_entry.entry_id = "test_entry"
    config_entry.title = "test"
    multi_manager = MultiManager(hass, config_entry)

    regular_tuya_device = make_regular_tuya_device()
    regular_tuya_manager = SimpleNamespace(
        device_map={DEVICE_ID: regular_tuya_device}, mq=None
    )
    sharing_manager = XTSharingDeviceManager(multi_manager, regular_tuya_manager)  # type: ignore[arg-type]
    sharing_manager.device_map[DEVICE_ID] = make_sharing_device()  # type: ignore[assignment]
    listener = RecordingListener(sharing_manager)
    sharing_manager.device_listeners.add(listener)

    overriden_map = sharing_manager.get_overriden_device_map()
    assert overriden_map is not None
    sharing_account = FakeAccount(
        "tuya_sharing", [overriden_map, sharing_manager.device_map]
    )
    accounts = [sharing_account]
    iot_map = None
    if with_iot:
        iot_map = XTDeviceMap({}, XTDeviceSourcePriority.TUYA_IOT)
        iot_map[DEVICE_ID] = make_iot_device(multi_manager)
        iot_account = FakeAccount("tuya_iot", [iot_map])
        accounts = [iot_account, sharing_account] if iot_first else [sharing_account, iot_account]
    for account in accounts:
        multi_manager.register_account(account)  # type: ignore[arg-type]

    asyncio.run(multi_manager.mm_update_device_cache())
    return SimpleNamespace(
        multi_manager=multi_manager,
        sharing_manager=sharing_manager,
        regular_tuya_device=regular_tuya_device,
        overriden_map=overriden_map,
        iot_map=iot_map,
        listener=listener,
    )


LINKED_ATTRIBUTES = ("status", "status_range", "function", "local_strategy")


def check(label: str, with_iot: bool, iot_first: bool = False) -> list[str]:
    env = build(with_iot, iot_first)
    master = env.multi_manager.device_map[DEVICE_ID]
    copies = {
        "regular_tuya": env.overriden_map[DEVICE_ID],
        "tuya_sharing": env.sharing_manager.device_map[DEVICE_ID],
    }
    if env.iot_map is not None:
        copies["tuya_iot"] = env.iot_map[DEVICE_ID]

    problems: list[str] = []
    for source, device in copies.items():
        for attribute in LINKED_ATTRIBUTES:
            if getattr(device, attribute) is not getattr(master, attribute):
                problems.append(f"{label}: {source}.{attribute} is a separate object")

    if with_iot:
        # The device reports a new drink and a new auto shut-off time over the
        # Tuya Sharing MQTT link, exactly as received from the cloud.
        env.sharing_manager._on_device_report(
            DEVICE_ID,
            [{"dpId": 6, "t": 1796727453703, "value": "CaffeLatte"}],
        )
        env.sharing_manager._on_device_report(
            DEVICE_ID,
            [{"dpId": 105, "t": 1796727453898, "value": "10Minutes"}],
        )
        reported = [codes for _, codes in env.listener.updates]
        if ["drink_set"] not in reported or ["aso_timer"] not in reported:
            problems.append(f"{label}: report was not dispatched ({reported})")
        if master.status.get("drink_set") != "CaffeLatte":
            problems.append(
                f"{label}: entity still reads drink_set={master.status.get('drink_set')!r} after the device reported 'CaffeLatte'"
            )
        if master.status.get("aso_timer") != "10Minutes":
            problems.append(
                f"{label}: entity still reads aso_timer={master.status.get('aso_timer')!r} after the device reported '10Minutes'"
            )

    # A standard DP keeps working in every setup.
    env.sharing_manager._on_device_report(
        DEVICE_ID, [{"dpId": 3, "t": 1796727453597, "value": "reset"}]
    )
    if master.status.get("work_state") != "reset":
        problems.append(
            f"{label}: entity still reads work_state={master.status.get('work_state')!r} after the device reported 'reset'"
        )
    return problems


def main() -> int:
    all_problems: list[str] = []
    all_problems += check("regular Tuya + Sharing", with_iot=False)
    all_problems += check("regular Tuya + Sharing + IoT", with_iot=True)
    all_problems += check("IoT + regular Tuya + Sharing", with_iot=True, iot_first=True)

    if all_problems:
        print("FAILED:")
        for problem in all_problems:
            print(f"  - {problem}")
        return 1
    print("ok: every source shares one status dict and reports reach the entity")
    return 0


if __name__ == "__main__":
    sys.exit(main())
