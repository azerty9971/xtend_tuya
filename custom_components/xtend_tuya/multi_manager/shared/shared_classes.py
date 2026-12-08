from __future__ import annotations
from typing import NamedTuple, Any, Optional, cast
from collections import UserDict
from dataclasses import dataclass, field, asdict
import copy
import json
from enum import StrEnum
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from tuya_sharing.strategy import (
    strategy as tuya_sharing_strategy,
)
from tuya_sharing import (
    CustomerDevice as TuyaDevice,
)
import custom_components.xtend_tuya.multi_manager.multi_manager as mm
import custom_components.xtend_tuya.multi_manager.shared.multi_device_listener as mdl
import custom_components.xtend_tuya.multi_manager.shared.services.services as services
import custom_components.xtend_tuya.util as util
import custom_components.xtend_tuya.entity as entity
from ...ha_tuya_integration.tuya_integration_imports import (
    TuyaDPType,
)
from ...const import (
    LOGGER,
    XTDeviceSourcePriority,
    XTEntityAccessMode,
    XTDeviceWatcherCategory,
    XTDeviceWatcherSpecialDevice,  # noqa: F401
)


class DeviceWatcher:
    def __init__(self, multi_manager: mm.MultiManager) -> None:
        self.watched_dev_id: dict[
            str, XTDeviceWatcherCategory | tuple[str, XTDeviceWatcherCategory]
        ] = {
            # "eb669c64d4253468bdiisw": XTDeviceWatcherCategory.MQTT | XTDeviceWatcherCategory.PLATFORM_EVENT | XTDeviceWatcherCategory.PLATFORM_CAMERA,
            # "bf62aed104ff5fa4b2xekz": XTDeviceWatcherCategory.PLATFORM_CAMERA,
            # "eba792ceaf7c7de77bg0zd": XTDeviceWatcherCategory.MQTT
            # | XTDeviceWatcherCategory.PLATFORM_EVENT,
            # "eb8bb5qft7riny17": XTDeviceWatcherCategory.MQTT
            # | XTDeviceWatcherCategory.PLATFORM_EVENT,
            # "bfaa30582e4990330f6rrw": (
            #     "colour_data",
            #     XTDeviceWatcherCategory.MQTT
            #     | XTDeviceWatcherCategory.PLATFORM_LIGHT
            #     | XTDeviceWatcherCategory.STATUS_CHANGES,
            # ),
            # "eb7390e135cc5cd63213qg": XTDeviceWatcherCategory.MQTT,
            # "vdevo172985271302839": XTDeviceWatcherCategory.PLATFORM_EVENT | XTDeviceWatcherCategory.VIRTUAL_STATE,
            # "bf022344b6e0cfd5dafh8e": XTDeviceWatcherCategory.MQTT,
            XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE: XTDeviceWatcherCategory.XT_PERFORMANCE,
            # "vdevo172985271302839": XTDeviceWatcherCategory.PLATFORM_LOCK,
            # "ebf857472d1a0bd943jqag": XTDeviceWatcherCategory.MQTT | XTDeviceWatcherCategory.IOT_API | XTDeviceWatcherCategory.SHARING_API | XTDeviceWatcherCategory.STATUS_CHANGES
            # "bf970988b7a2d61f1fvhts": XTDeviceWatcherCategory.PLATFORM_LOCK | XTDeviceWatcherCategory.MQTT | XTDeviceWatcherCategory.IOT_API | XTDeviceWatcherCategory.SHARING_API | XTDeviceWatcherCategory.STATUS_CHANGES,
            # "bf37b3189473fa91029zbc": XTDeviceWatcherCategory.PLATFORM_LOCK | XTDeviceWatcherCategory.MQTT | XTDeviceWatcherCategory.IOT_API | XTDeviceWatcherCategory.SHARING_API | XTDeviceWatcherCategory.STATUS_CHANGES,
            # "bfb3bfdad8686c72dcx8h0": XTDeviceWatcherCategory.PLATFORM_LOCK | XTDeviceWatcherCategory.MQTT | XTDeviceWatcherCategory.IOT_API | XTDeviceWatcherCategory.SHARING_API | XTDeviceWatcherCategory.STATUS_CHANGES,
        }
        self.multi_manager = multi_manager

    def is_watched(
        self,
        dev_id: str,
        category_list: list[XTDeviceWatcherCategory],
        category_parameter: str | None = None,
    ) -> bool:
        if dev_id not in self.watched_dev_id:
            return False
        for category in category_list:
            if isinstance(self.watched_dev_id[dev_id], tuple):
                watched_category_paramter, watched_category = self.watched_dev_id[
                    dev_id
                ]
                if (
                    category_parameter is not None
                    and category_parameter != watched_category_paramter
                ):
                    return False
                if category in watched_category:
                    return True
            else:
                if category in self.watched_dev_id[dev_id]:
                    return True
        return False

    def report_message(
        self,
        dev_id: str,
        message: str,
        category: XTDeviceWatcherCategory,
        device: XTDevice | None = None,
        print_stack: bool = False,
        category_parameter: str | None = None,
        method: str = "debug"
    ):
        method_call = getattr(LOGGER, method, None)
        if method_call is None or callable(method_call) is False:
            method_call = LOGGER.warning
        if self.is_watched(
            dev_id,
            XTDeviceWatcherCategory.get_unique_flags(category),
            category_parameter,
        ):
            if dev_id in self.multi_manager.device_map:
                managed_device = self.multi_manager.device_map[dev_id]
                method_call(
                    f"DeviceWatcher for {managed_device.name} ({dev_id}): {message}",
                    stack_info=print_stack,
                )
            elif device:
                method_call(
                    f"DeviceWatcher for {device.name} ({dev_id}): {message}",
                    stack_info=print_stack,
                )
            else:
                method_call(f"{message}", stack_info=print_stack)


class HomeAssistantXTData(NamedTuple):
    """Tuya data stored in the Home Assistant data object."""

    multi_manager: mm.MultiManager | None = None
    listener: mdl.MultiDeviceListener | None = None
    service_manager: services.ServiceManager | None = None

    @property
    def manager(self) -> mm.MultiManager | None:
        return self.multi_manager


type XTConfigEntry = ConfigEntry[HomeAssistantXTData]


@dataclass
class XTDeviceStatusFunctionShared:
    code: str = ""
    type: TuyaDPType | None = None
    values: str = "{}"
    dp_id: int = 0


@dataclass
class XTDeviceStatusRange(XTDeviceStatusFunctionShared):

    report_type: Optional[str] = None

    def __repr__(self) -> str:
        return f"StatusRange(code={self.code}, type={self.type}, values={self.values}, dp_id={self.dp_id}), report_type={self.report_type})"

    @staticmethod
    def from_compatible_status_range(status_range: Any):
        if hasattr(status_range, "code"):
            code = status_range.code
        else:
            code = ""
        if hasattr(status_range, "type"):
            type = TuyaDPType.try_parse(status_range.type)
        else:
            type = None
        if hasattr(status_range, "values"):
            values = status_range.values
        else:
            values = "{}"
        if hasattr(status_range, "dp_id"):
            dp_id = status_range.dp_id
        else:
            dp_id = 0
        if hasattr(status_range, "report_type"):
            report_type = status_range.report_type
        else:
            report_type = None
        return XTDeviceStatusRange(
            code=code, type=type, values=values, dp_id=dp_id, report_type=report_type
        )


@dataclass
class XTDeviceFunction(XTDeviceStatusFunctionShared):
    desc: str = ""
    name: str = ""

    def __repr__(self) -> str:
        return f"Function(code={self.code}, type={self.type}, desc={self.desc}, name={self.name}, values={self.values}, dp_id={self.dp_id})"

    @staticmethod
    def from_compatible_function(function: Any):
        if hasattr(function, "code"):
            code = function.code
        else:
            code = ""
        if hasattr(function, "type"):
            type = TuyaDPType.try_parse(function.type)
        else:
            type = None
        if hasattr(function, "values"):
            values = function.values
        else:
            values = "{}"
        if hasattr(function, "desc"):
            desc = function.desc
        else:
            desc = ""
        if hasattr(function, "name"):
            name = function.name
        else:
            name = ""
        if hasattr(function, "dp_id"):
            dp_id = function.dp_id
        else:
            dp_id = 0
        return XTDeviceFunction(
            code=code, type=type, desc=desc, name=name, values=values, dp_id=dp_id
        )


class XTDevice(TuyaDevice):
    id: str
    name: str
    local_key: str
    category: str
    product_id: str
    product_name: str
    sub: bool
    uuid: str
    asset_id: str
    online: bool
    icon: str
    ip: str
    time_zone: str
    active_time: int
    create_time: int
    update_time: int
    set_up: Optional[bool] = False
    support_local: Optional[bool] = False
    local_strategy: dict[int, dict[str, Any]] = {}
    source: str
    online_states: dict[str, bool]
    data_model: dict[str, Any]
    function: dict[str, XTDeviceFunction]
    status_range: dict[str, XTDeviceStatusRange]
    force_open_api: Optional[bool] = False
    device_source_priority: int | None = None
    force_compatibility: bool = (
        False  # Force the device functions/status_range/state to remain untouched after merging
    )
    device_preference: dict[str, Any] = {}
    original_device: Any = None
    device_map: XTDeviceMap | None = None

    FIELDS_TO_EXCLUDE_FROM_SYNC: list[str] = [
        "id",
        "device_map",
        "device_source_priority",
        "original_device",
        "source",
    ]

    class XTDevicePreference(StrEnum):
        IS_A_COVER_DEVICE = "IS_A_COVER_DEVICE"
        CLIMATE_DEVICE_ENTITY = "CLIMATE_DEVICE_ENTITY"
        COVER_DEVICE_ENTITIES = "COVER_DEVICE_ENTITIES"
        LOCK_DEVICE_ENTITY = "LOCK_DEVICE_ENTITY"
        LOCK_MANUAL_UNLOCK_COMMAND = "LOCK_MANUAL_UNLOCK_COMMAND"
        LOCK_GET_SUPPORTED_UNLOCK_TYPES = "LOCK_GET_SUPPORTED_UNLOCK_TYPES"
        LOCK_GET_DOOR_LOCK_PASSWORD_TICKET = "LOCK_GET_DOOR_LOCK_PASSWORD_TICKET"
        LOCK_CALL_DOOR_OPERATE = "LOCK_CALL_DOOR_OPERATE"
        LOCK_CALL_DOOR_OPEN = "LOCK_CALL_DOOR_OPEN"
        HANDLED_DPCODES = "HANDLED_DPCODES"

    @dataclass
    class XTDeviceDPCodeInformation:
        # From status_range/function
        dpcode: str
        dpid: int | None = None
        dptype: TuyaDPType | None = None
        in_status_range: bool = False
        in_function: bool = False
        in_local_strategy: bool = False
        human_name: str = ""

        # From LocalStrategy
        read_only: bool = False
        write_only: bool = False
        read_write: bool = False
        access_mode: str | None = None
        min: int | None = None
        max: int | None = None
        scale: int | None = None
        step: int | None = None
        unit: str | None = None
        range: list[str] = field(default_factory=list)
        label: list[str] = field(default_factory=list)
        value_convert: str | None = None
        config_item: dict[str, Any] = field(default_factory=dict)
        value_descr_dict: dict[str, Any] = field(default_factory=dict)

    def __init__(self, **kwargs: Any) -> None:
        self.id: str = ""
        self.source = ""
        self.online_states = {}
        self.data_model = {}
        self.force_open_api = False
        self.name: str = ""
        self.local_key: str = ""
        self.category: str = ""
        self.product_id: str = ""
        self.product_name: str = ""
        self.sub: bool = False
        self.uuid: str = ""
        self.asset_id: str = ""
        self.online: bool = False
        self.icon: str = ""
        self.ip: str = ""
        self.time_zone: str = ""
        self.active_time = 0
        self.create_time = 0
        self.update_time = 0
        self.set_up: bool | None = False
        self.support_local: bool | None = False

        self.local_strategy = {}
        self.status = {}
        self.function = {}  # type: ignore
        self.status_range = {}  # type: ignore
        self.device_preference = {}
        self.device_map: XTDeviceMap | None = None
        super().__init__(**kwargs)

    def __repr__(self) -> str:
        function_str = "Functions:\r\n"
        for function in self.function.values():
            function_str += f"{function}\r\n"
        status_range_str = "StatusRange:\r\n"
        for status_range in self.status_range.values():
            status_range_str += f"{status_range}\r\n"
        status_str = "Status:\r\n"
        for code in self.status:
            status_str += f"{code}: {self.status[code]}\r\n"
        local_strategy_str = "LocalStrategy:\r\n"
        for dpId in self.local_strategy:
            local_strategy_str += f"{dpId}\r\n{self.local_strategy[dpId]}\r\n"

        return f"Device {self.name}:\r\n{function_str}{status_range_str}{status_str}{local_strategy_str}"
        # return f"Device {self.name}:\r\n{self.source}"

    def set_device_map(self, device_map: XTDeviceMap):
        self.device_map = device_map

    def __deepcopy__(self, memo: dict[int, Any]) -> XTDevice:
        # A device references its whole XTDeviceMap, and original_device links
        # it to another live device. A naive deepcopy follows both and copies
        # the entire device inventory for every single device copy — on a real
        # account this turned each merge_devices() backup into a copy of all
        # devices and pegged the event loop for minutes during setup.
        # A copy is a data snapshot: drop the live links instead of copying
        # the world behind them.
        cls = self.__class__
        new = cls.__new__(cls)
        memo[id(self)] = new
        for key, value in self.__dict__.items():
            if key in ("device_map", "original_device"):
                object.__setattr__(new, key, None)
            else:
                object.__setattr__(new, key, copy.deepcopy(value, memo))
        return new

    def __setattr__(self, attr, value):
        super().__setattr__(attr, value)
        if attr not in XTDevice.FIELDS_TO_EXCLUDE_FROM_SYNC:
            if (
                self.original_device is not None
                and hasattr(self.original_device, attr)
                and getattr(self.original_device, attr) != value
            ):
                setattr(self.original_device, attr, value)
            XTDeviceMap.set_device_key_value_multimap(self.id, attr, value)

    def apply_dpcode_strategy(
        self, dpcode: str, value: Any, multi_manager: mm.MultiManager | None = None
    ) -> Any:
        local_value = value
        if dpcode_information := self.get_dpcode_information(dpcode=dpcode):
            strategy_name = dpcode_information.value_convert
            config_item = dpcode_information.config_item
            dp_item = (dpcode, value)
            try:
                _, new_value = tuya_sharing_strategy.convert(
                    strategy_name, dp_item, config_item
                )
                local_value = new_value
            except Exception as e:
                if (
                    multi_manager is not None
                    and multi_manager.device_watcher.is_watched(
                        self.id, [XTDeviceWatcherCategory.STATUS_CHANGES], dpcode
                    )
                ):
                    LOGGER.exception(e)
        return local_value

    @staticmethod
    def from_compatible_device(
        device: Any,
        source: str = "Compatible device",
        device_source_priority: int | None = None,
        keep_synced_with_original: bool = False,
    ) -> XTDevice:
        # If the device is already an XT device return it right away
        if isinstance(device, XTDevice):
            return device

        new_device = XTDevice(**device.__dict__)
        new_device.source = source
        new_device.device_source_priority = device_source_priority
        if keep_synced_with_original:
            new_device.original_device = device

        # Reuse the references from the original device
        if hasattr(device, "local_strategy"):
            new_device.local_strategy = device.local_strategy
        if hasattr(device, "status"):
            new_device.status = device.status
        if hasattr(device, "function"):
            new_device.function = device.function
        if hasattr(device, "status_range"):
            new_device.status_range = device.status_range

        return new_device

    """def copy_data_from_device(source_device, dest_device) -> None:
        if hasattr(source_device, "online") and hasattr(dest_device, "online"):
            dest_device.online = source_device.online
        if hasattr(source_device, "name") and hasattr(dest_device, "name"):
            dest_device.name = source_device.name
        if hasattr(source_device, "status") and hasattr(dest_device, "status"):
            for code, value in source_device.status.items():
                dest_device.status[code] = value"""

    def get_copy(self) -> XTDevice:
        return copy.deepcopy(self)

    def get_multi_manager(self, hass: HomeAssistant) -> mm.MultiManager | None:
        return util.get_device_multi_manager(hass=hass, device=self)

    def get_preference(
        self, pref_id: str, ret_val_if_missing: Any | None = None
    ) -> Any | None:
        return self.device_preference.get(pref_id, ret_val_if_missing)

    def set_preference(self, pref_id: str, pref_val: Any):
        self.device_preference[pref_id] = pref_val

    def get_all_status_code_aliases(self) -> dict[str, str]:
        return_list: dict[str, str] = {}
        for local_strategy in self.local_strategy.values():
            if status_code := local_strategy.get("status_code", None):
                for alias in local_strategy.get("status_code_alias", {}):
                    return_list[alias] = status_code
        return return_list

    def get_status_code_aliases(self, status_code: str) -> list[str]:
        alias_list: list[str] = []
        for local_strategy in self.local_strategy.values():
            if local_strategy.get("status_code", None) == status_code:
                alias_list.extend(local_strategy.get("status_code_alias", []))
        return alias_list

    def replace_status_code_with_another(
        self,
        orig_status_code: str,
        new_status_code: str,
        skip_force_compatibility: bool = False,
    ):
        if self.force_compatibility is True and skip_force_compatibility is False:
            LOGGER.debug(
                f"Device {self.name} is set to force compatibility. Cannot replace status code {orig_status_code} with {new_status_code}."
            )
            return
        # LOGGER.debug(f"Replacing {orig_status} with {new_status} in {device.name}")
        if orig_status_code in self.status_range:
            self.status_range[new_status_code] = self.status_range.pop(orig_status_code)
            self.status_range[new_status_code].code = new_status_code

        if orig_status_code in self.function:
            self.function[new_status_code] = self.function.pop(orig_status_code)
            self.function[new_status_code].code = new_status_code

        if orig_status_code in self.status:
            self.status[new_status_code] = self.status.pop(orig_status_code)

        for dpId in self.local_strategy:
            status_code = self.local_strategy[dpId].get("status_code")
            status_alias: list = self.local_strategy[dpId].get("status_code_alias", [])
            if status_code == orig_status_code:
                self.local_strategy[dpId]["status_code"] = new_status_code
                if new_status_code in status_alias:
                    status_alias.remove(new_status_code)
                if orig_status_code not in status_alias:
                    status_alias.append(orig_status_code)
                self.local_strategy[dpId]["status_code_alias"] = status_alias
                if config_item := self.local_strategy[dpId].get("config_item", None):
                    if status_formats := config_item.get("statusFormat", None):
                        status_formats_dict: dict = json.loads(status_formats)
                        for first_key in status_formats_dict:
                            status_formats_dict[new_status_code] = (
                                status_formats_dict.pop(first_key)
                            )
                            break
                        config_item["statusFormat"] = json.dumps(status_formats_dict)
                break

    def get_dpcode_information(
        self, dpcode: str | None = None, dpid: int | None = None
    ) -> XTDevice.XTDeviceDPCodeInformation | None:
        if dpcode is None and dpid is None:
            return None
        if dpcode is None and dpid is not None and dpid in self.local_strategy:
            dpcode = self.local_strategy[dpid].get("status_code")
        if dpcode is None:
            return None
        dp_info: XTDevice.XTDeviceDPCodeInformation = (
            XTDevice.XTDeviceDPCodeInformation(
                dpcode=dpcode,
                dpid=dpid,
                human_name=entity.XTEntity.get_human_name(technical_name=dpcode),
            )
        )
        if function := self.function.get(dpcode):
            if function.dp_id is not None and function.dp_id != 0:
                dp_info.dpid = function.dp_id
            dp_info.dptype = function.type
            dp_info.in_function = True
        if status_range := self.status_range.get(dpcode):
            if (
                dp_info.dpid is None
                and status_range.dp_id is not None
                and status_range.dp_id != 0
            ):
                dp_info.dpid = status_range.dp_id
            if dp_info.dptype is None:
                dp_info.dptype = status_range.type
            dp_info.in_status_range = True

        if dp_info.dpid is not None:
            if local_strategy := self.local_strategy.get(dp_info.dpid):
                dp_info.in_local_strategy = True
                dp_info.value_convert = local_strategy.get("value_convert")
                if access_mode := local_strategy.get("access_mode"):
                    dp_info.access_mode = access_mode
                    match access_mode:
                        case XTEntityAccessMode.READ_ONLY:
                            dp_info.read_only = True
                            dp_info.write_only = False
                            dp_info.read_write = False
                        case XTEntityAccessMode.READ_WRITE:
                            dp_info.read_only = False
                            dp_info.write_only = False
                            dp_info.read_write = True
                        case XTEntityAccessMode.WRITE_ONLY:
                            dp_info.read_only = False
                            dp_info.write_only = True
                            dp_info.read_write = False
                if config_item := local_strategy.get("config_item"):
                    dp_info.config_item = config_item
                    if dp_info.dptype is None:
                        if ls_dptype := config_item.get("valueType"):
                            dp_info.dptype = TuyaDPType.try_parse(ls_dptype)
                    if ls_value_descr := config_item.get("valueDesc"):
                        try:
                            value_descr_dict = cast(
                                dict[str, Any], json.loads(ls_value_descr)
                            )
                            dp_info.unit = value_descr_dict.get("unit")
                            dp_info.min = value_descr_dict.get("min")
                            dp_info.max = value_descr_dict.get("max")
                            dp_info.scale = value_descr_dict.get("scale")
                            dp_info.step = value_descr_dict.get("step")
                            dp_info.range = value_descr_dict.get("range", [])
                            dp_info.label = value_descr_dict.get("label", [])
                            dp_info.value_descr_dict = value_descr_dict
                        except Exception:
                            pass

        # Break the memory links to avoid changes from outside
        return copy.deepcopy(dp_info)

    def set_dpcode_information(
        self, new_dpcode_info: XTDevice.XTDeviceDPCodeInformation
    ) -> bool:
        value_modified: bool = False
        cur_dpcode_info = self.get_dpcode_information(
            dpcode=new_dpcode_info.dpcode, dpid=new_dpcode_info.dpid
        )
        if cur_dpcode_info is None:
            return False
        new_dpcode_info_dict = asdict(new_dpcode_info)
        cur_dpcode_info_dict = asdict(cur_dpcode_info)
        changed_fields: list[str] = []
        processed_fields: list[str] = []
        for key in new_dpcode_info_dict:
            if cur_dpcode_info_dict[key] != new_dpcode_info_dict[key]:
                changed_fields.append(key)
        # LOGGER.warning(f"set_dpcode_information: {changed_fields=}")
        if "dpcode" in changed_fields or "dpid" in changed_fields:
            LOGGER.warning(
                f"Changing DPCode or DPId is not yet supported ({self.name} => {cur_dpcode_info.dpcode}({cur_dpcode_info.dpid}) <=> {new_dpcode_info.dpcode}({new_dpcode_info.dpid}))"
            )
            return False
        if cur_dpcode_info.in_status_range:
            mod_status_range = self.status_range[cur_dpcode_info.dpcode]
            if "dptype" in changed_fields:
                mod_status_range.type = new_dpcode_info.dptype
                value_modified = True
                if "dptype" not in processed_fields:
                    processed_fields.append("dptype")
        if cur_dpcode_info.in_function:
            mod_function = self.function[cur_dpcode_info.dpcode]
            if "dptype" in changed_fields:
                mod_function.type = new_dpcode_info.dptype
                value_modified = True
                if "dptype" not in processed_fields:
                    processed_fields.append("dptype")
        if cur_dpcode_info.in_local_strategy and cur_dpcode_info.dpid is not None:
            mod_ls = self.local_strategy[cur_dpcode_info.dpid]

            config_item = mod_ls.get("config_item")
            if config_item is not None:
                if "dptype" in changed_fields:
                    config_item["valueType"] = new_dpcode_info.dptype
                    value_modified = True
                    if "dptype" not in processed_fields:
                        processed_fields.append("dptype")

        for test_field in changed_fields:
            if test_field not in processed_fields:
                LOGGER.warning(
                    f"Unprocessed change for {self.name}({cur_dpcode_info.dpcode}): {test_field}"
                )

        return value_modified

    @staticmethod
    def get_empty_local_strategy_dp_id(device: XTDevice) -> int | None:
        if not hasattr(device, "local_strategy"):
            return None
        base_id = 10000
        while True:
            if base_id in device.local_strategy:
                base_id += 1
                continue
            return base_id


class XTDeviceMap(UserDict[str, XTDevice]):
    device_source_priority: XTDeviceSourcePriority | None = None
    master_device_map: list[XTDeviceMap] = []

    def __init__(
        self, iterable, device_source_priority: XTDeviceSourcePriority | None = None
    ):
        super().__init__(**iterable)
        self.device_source_priority = device_source_priority
        for device in self.values():
            device.set_device_map(self)

    @staticmethod
    def clear_master_device_map():
        XTDeviceMap.master_device_map = []

    @staticmethod
    def register_device_map(device_map: XTDeviceMap):
        # Compare by identity: two maps holding the same device ids are equal
        # (devices compare by id), so "in" would skip every map but the first.
        if not any(
            registered_map is device_map
            for registered_map in XTDeviceMap.master_device_map
        ):
            XTDeviceMap.master_device_map.append(device_map)

    @staticmethod
    def unregister_device_map(device_map: XTDeviceMap):
        XTDeviceMap.master_device_map = [
            registered_map
            for registered_map in XTDeviceMap.master_device_map
            if registered_map is not device_map
        ]

    @staticmethod
    def set_device_key_value_multimap(device_id: str, key: str, value: Any):
        if key in XTDevice.FIELDS_TO_EXCLUDE_FROM_SYNC:
            return None
        for device_map in XTDeviceMap.master_device_map:
            device_map.set_device_key_value(device_id, key, value)

    # The four DP dicts a device carries. A mirrored write must never shrink
    # one of these by half or more: the copies of one device differ in how
    # much they know (a sharing-account copy has 2 DPs, an OpenAPI copy ~30),
    # and syncing the poorer copy onto the richer one strips the entities
    # of every DP the poorer source can't see. Sizes below 4 are too small
    # to judge, and a richer copy still upgrades a poorer one.
    _DP_DICT_ATTRS = ("function", "status_range", "status", "local_strategy")
    _DP_COLLAPSE_MIN_SIZE = 4

    @staticmethod
    def is_dp_collapse(old: Any, new: Any) -> bool:
        """Mirrored in tests/test_multimap_mirror_guard.py — keep in sync."""
        if not isinstance(old, dict) or not isinstance(new, dict):
            return False
        if len(old) < XTDeviceMap._DP_COLLAPSE_MIN_SIZE:
            return False
        return len(new) * 2 <= len(old)

    def set_device_key_value(self, device_id: str, key: str, value: Any):
        if key in XTDevice.FIELDS_TO_EXCLUDE_FROM_SYNC:
            return None
        if device := self.get(device_id):
            if not hasattr(device, key):
                return None
            current_value = getattr(device, key)
            if current_value is value:
                return None
            # Mutable containers (status, status_range, function,
            # local_strategy, ...) have to be the very same object in every
            # device map: a copy that is merely equal stays behind as soon as
            # one side is updated, and entities then read stale values.
            if (
                isinstance(value, (dict, list, set, UserDict))
                or current_value != value
            ):
                if key in XTDeviceMap._DP_DICT_ATTRS and XTDeviceMap.is_dp_collapse(
                    current_value, value
                ):
                    return None
                setattr(device, key, value)


class XTTrackedDictionnary(UserDict):
    def __init__(
        self,
        multi_manager: mm.MultiManager,
        device: XTDevice,
        dict: dict | None = None,
        /,
        **kwargs,
    ):
        self.original_dict: dict | None = None
        self.multi_manager = multi_manager
        self.device = device
        super().__init__(dict, **kwargs)
        self.original_dict = dict

    def __getitem__(self, key):
        # LOGGER.warning(f"__getitem__: {key}")
        if self.original_dict is not None:
            return self.original_dict.__getitem__(key)
        else:
            return super().__getitem__(key)

    def __setitem__(self, key, item):
        self.multi_manager.device_watcher.report_message(
            self.device.id,
            f"Tracked dictionnary SET: {key} => {item}",
            XTDeviceWatcherCategory.STATUS_CHANGES,
            self.device,
            True,
            key,
        )
        if self.original_dict is not None:
            super().__setitem__(key, item)
            return self.original_dict.__setitem__(key, item)
        else:
            return super().__setitem__(key, item)
