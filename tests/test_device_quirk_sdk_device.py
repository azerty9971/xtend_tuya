"""XTDevice must expose `quirk` and `sdk_device` for HA 2027.1.

tuya-device-handlers 2027.1.0 reads `device.quirk` unconditionally
(type_information.find_dpcode) and HA core's Tuya entity code accesses
`device.sdk_device` (`.online` / `.set_up`). XTDevice defined neither,
so every platform setup failed with AttributeError (issue #1189).

Standalone: run with an env that has homeassistant installed:
  python tests/test_device_quirk_sdk_device.py
"""

import copy
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

try:
    from custom_components.xtend_tuya.multi_manager.shared.shared_classes import (
        XTDevice,
        XTDeviceMap,
    )
except ImportError as exc:
    print(f"SKIP: needs an env with homeassistant installed ({exc})")
    sys.exit(0)


XTDeviceMap.clear_master_device_map()

d = XTDevice()
d.id = "bf00000000000000000001"
d.name = "Gate"
d.online = True

# 1. Default: no quirk applies, and reading it must not raise.
assert d.quirk is None

# 2. XTDevice is its own SDK device.
assert d.sdk_device is d
assert d.sdk_device.online == d.online
d.sdk_device.set_up = True
assert d.set_up is True, "sdk_device.set_up must write through to the device"

# 3. Assigning sdk_device must not shadow the property.
d.sdk_device = object()
assert d.sdk_device is d

# 4. Both attributes are excluded from the multi-map sync machinery.
assert "quirk" in XTDevice.FIELDS_TO_EXCLUDE_FROM_SYNC
assert "sdk_device" in XTDevice.FIELDS_TO_EXCLUDE_FROM_SYNC

# 5. Setting a quirk must not sync it to original_device.
other = XTDevice()
other.id = "bf00000000000000000002"
d.original_device = other
d.quirk = "sentinel-quirk"
assert d.quirk == "sentinel-quirk"
assert other.quirk is None, "quirk leaked to original_device through sync"

# 6. Deepcopy: the copy is its own sdk_device and keeps quirk=None default.
fresh = XTDevice()
fresh.id = "bf00000000000000000003"
cp = copy.deepcopy(fresh)
assert cp.sdk_device is cp
assert cp.quirk is None

# 7. from_compatible_device preserves an already-initialised quirk.
source = types.SimpleNamespace(id="bf00000000000000000004", quirk="kept-quirk")
converted = XTDevice.from_compatible_device(source)
assert converted.quirk == "kept-quirk"
assert converted.sdk_device is converted

print("ok: quirk defaults to None, sdk_device is self, deepcopy/conversion sane")
