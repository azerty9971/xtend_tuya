from __future__ import annotations
import asyncio
import requests
import json
from datetime import datetime, timedelta
import copy
from typing import Optional, Literal, Any
from enum import StrEnum
from webrtc_models import (
    RTCIceCandidateInit,
)
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.issue_registry import (
    IssueSeverity,
)
from ....lib.tuya_iot import (
    AuthType,
    TuyaTokenInfo,
)
from .xt_tuya_iot_openapi import (
    XTIOTOpenAPI,
)
from .xt_tuya_iot_manager import (
    XTIOTDeviceManager,
)
from ...shared.interface.device_manager import (
    XTDeviceManagerInterface,
    WebRTCSendMessage,
)
from ...shared.shared_classes import (
    XTConfigEntry,
    XTDeviceMap,
)
from ...shared.threading import (
    XTEventLoopProtector,
)
from .const import (
    CONF_NO_OPENAPI,
    CONF_ACCESS_ID,
    CONF_AUTH_TYPE,
    CONF_ENDPOINT_OT,
    CONF_ACCESS_SECRET,
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_COUNTRY_CODE,
    CONF_APP_TYPE,
)
from .xt_tuya_iot_data import (
    TuyaIOTData,
)
from .xt_tuya_iot_home_manager import (
    XTIOTHomeManager,
)
from ...multi_manager import (
    MultiManager,
    XTDevice,
)
from ....const import (
    DOMAIN,
    MESSAGE_SOURCE_TUYA_IOT,
    LOGGER,
    TUYA_DISCOVERY_NEW,
    TUYA_HA_SIGNAL_UPDATE_ENTITY,
    XTDeviceSourcePriority,
    XTLockingMechanism,
    XTMultiManagerProperties,
    XTIRHubInformation,
    XTIRRemoteInformation,
    XTIRRemoteKeysInformation,
    XTDeviceWatcherCategory,
    XTDeviceWatcherSpecialDevice,
    XTWebRTCStreamQuality,
    XTMultiManagerPostSetupCallbackPriority,  # noqa: F401
)


def get_plugin_instance() -> XTTuyaIOTDeviceManagerInterface | None:
    return XTTuyaIOTDeviceManagerInterface()


class XTTuyaIOTDeviceManagerInterface(XTDeviceManagerInterface):
    def __init__(self) -> None:
        super().__init__()
        self.iot_account: TuyaIOTData | None = None
        self.hass: HomeAssistant | None = None

    def get_type_name(self) -> str:
        return MESSAGE_SOURCE_TUYA_IOT

    def is_type_initialized(self) -> bool:
        return self.iot_account is not None

    async def setup_from_entry(
        self,
        hass: HomeAssistant,
        config_entry: XTConfigEntry,
        multi_manager: MultiManager,
    ) -> None:
        last_time = datetime.now()
        self.multi_manager: MultiManager = multi_manager
        self.hass = hass
        self.iot_account = await self._init_from_entry(hass, config_entry)
        if self.iot_account:
            self.multi_manager.register_account(self)
        self.multi_manager.device_watcher.report_message(
            XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
            f"Xtended Tuya {config_entry.title} {datetime.now() - last_time} for setup_from_entry {self.get_type_name()}",
            XTDeviceWatcherCategory.XT_PERFORMANCE,
            None,
            False,
        )

    async def _init_from_entry(
        self, hass: HomeAssistant, config_entry: XTConfigEntry
    ) -> TuyaIOTData | None:
        if (
            config_entry.options is None
            or CONF_AUTH_TYPE not in config_entry.options
            or CONF_ENDPOINT_OT not in config_entry.options
            or CONF_ACCESS_ID not in config_entry.options
            or CONF_ACCESS_SECRET not in config_entry.options
            or CONF_USERNAME not in config_entry.options
            or CONF_PASSWORD not in config_entry.options
            or CONF_COUNTRY_CODE not in config_entry.options
            or CONF_APP_TYPE not in config_entry.options
        ):
            if (
                CONF_NO_OPENAPI in config_entry.options
                and config_entry.options[CONF_NO_OPENAPI] is True
            ):
                return None
            self.multi_manager.raise_issue(
                is_fixable=False,
                severity=IssueSeverity.WARNING,
                translation_key="tuya_iot_not_configured",
                translation_placeholders={
                    "name": DOMAIN,
                    "config_entry_id": config_entry.title or "Config entry not found",
                },
                learn_more_url="https://github.com/azerty9971/xtend_tuya/blob/main/docs/cloud_credentials.md",
            )
            return None
        auth_type = AuthType(config_entry.options[CONF_AUTH_TYPE])
        token_info = TuyaTokenInfo()
        non_user_api = XTIOTOpenAPI(
            multi_manager=self.multi_manager,
            endpoint=config_entry.options[CONF_ENDPOINT_OT],
            access_id=config_entry.options[CONF_ACCESS_ID],
            access_secret=config_entry.options[CONF_ACCESS_SECRET],
            shared_token_info=token_info,
            auth_type=auth_type,
            non_user_specific_api=True,
        )
        api = XTIOTOpenAPI(
            multi_manager=self.multi_manager,
            endpoint=config_entry.options[CONF_ENDPOINT_OT],
            access_id=config_entry.options[CONF_ACCESS_ID],
            access_secret=config_entry.options[CONF_ACCESS_SECRET],
            shared_token_info=token_info,
            auth_type=auth_type,
            non_user_specific_api=False,
        )
        # self.multi_manager.add_post_setup_callback(XTMultiManagerPostSetupCallbackPriority.PRIORITY999, api.print_request_log)
        self.multi_manager.add_post_setup_callback(
            XTMultiManagerPostSetupCallbackPriority.PRIORITY999,
            self.multi_manager.storage_manager.save_store,
        )
        api.set_dev_channel("hass")
        try:
            connect_non_user_api = (
                await XTEventLoopProtector.execute_out_of_event_loop_and_return(
                    non_user_api.connect
                )
            )
            if auth_type == AuthType.CUSTOM:
                connect_user_api = (
                    await XTEventLoopProtector.execute_out_of_event_loop_and_return(
                        api.connect,
                        config_entry.options[CONF_USERNAME],
                        config_entry.options[CONF_PASSWORD],
                    )
                )
            else:
                connect_user_api = (
                    await XTEventLoopProtector.execute_out_of_event_loop_and_return(
                        api.connect,
                        config_entry.options[CONF_USERNAME],
                        config_entry.options[CONF_PASSWORD],
                        config_entry.options[CONF_COUNTRY_CODE],
                        config_entry.options[CONF_APP_TYPE],
                    )
                )
            user_api_valid = (
                await XTEventLoopProtector.execute_out_of_event_loop_and_return(
                    api.test_validity
                )
            )
        except requests.exceptions.RequestException as e:
            LOGGER.error(f"Tuya IOT request didn't work: {e}")
            self.multi_manager.raise_issue(
                is_fixable=False,
                severity=IssueSeverity.ERROR,
                translation_key="tuya_iot_failed_request",
                translation_placeholders={
                    "name": DOMAIN,
                    "config_entry_id": config_entry.title or "Config entry not found",
                },
            )
            return None

        if (
            connect_user_api.get("success", False) is False
            or connect_non_user_api.get("success", False) is False
            or user_api_valid is False
        ):
            if connect_user_api.get("success", False) is False:
                LOGGER.error(f"Error connecting the USER api: {connect_user_api}")
            if connect_non_user_api.get("success", False) is False:
                LOGGER.error(
                    f"Error connecting the NON-USER api: {connect_non_user_api}"
                )
            if user_api_valid is False:
                LOGGER.error(f"Error validating the USER api: {user_api_valid}")
            self.multi_manager.raise_issue(
                is_fixable=False,
                severity=IssueSeverity.ERROR,
                translation_key="tuya_iot_failed_login",
                translation_placeholders={
                    "name": DOMAIN,
                    "config_entry_id": config_entry.title or "Config entry not found",
                },
                learn_more_url="https://github.com/azerty9971/xtend_tuya/blob/main/docs/renew_cloud_credentials.md",
            )
            return None
        device_manager = XTIOTDeviceManager(self.multi_manager, api, non_user_api)
        device_ids: list[str] = list()
        home_manager = XTIOTHomeManager(api, device_manager, self.multi_manager)
        device_manager.add_device_listener(self.multi_manager.multi_device_listener)  # type: ignore
        return TuyaIOTData(
            device_manager=device_manager,
            mq=device_manager.mq,
            device_ids=device_ids,
            home_manager=home_manager,
        )

    async def update_device_cache(self):
        if self.iot_account is None:
            return None
        await self.iot_account.home_manager.async_update_device_cache()
        new_device_ids: list[str] = [
            device_id for device_id in self.iot_account.device_manager.device_map
        ]
        self.iot_account.device_ids.clear()
        self.iot_account.device_ids.extend(new_device_ids)

    def get_available_device_maps(self) -> list[XTDeviceMap]:
        if self.iot_account is None:
            return []
        return [self.iot_account.device_manager.device_map]

    def refresh_mq(self):
        pass

    def remove_device_listeners(self) -> None:
        if self.iot_account is None:
            return None
        self.iot_account.device_manager.remove_device_listener(
            self.multi_manager.multi_device_listener  # type: ignore
        )

    def unload(self):
        pass

    def on_message(self, msg: dict):
        if self.iot_account is None:
            return None
        self.iot_account.device_manager.on_message(msg)  # type: ignore

    def query_scenes(self) -> list:
        # return self.iot_account.home_manager.query_scenes()
        # Scenes should be handled by tuya_sharing
        return []

    def get_device_stream_allocate(
        self, device_id: str, stream_type: Literal["flv", "hls", "rtmp", "rtsp"]
    ) -> Optional[str]:
        if self.iot_account is None:
            return None
        if device_id in self.iot_account.device_ids:
            return self.iot_account.device_manager.get_device_stream_allocate(
                device_id, stream_type
            )

    def get_device_registry_identifiers(self) -> list[str]:
        return [DOMAIN]

    def get_domain_identifiers_of_device(self, device_id: str) -> list:
        return [DOMAIN]

    def on_update_device(self, device: XTDevice) -> list[str] | None:
        if self.iot_account is None:
            return None
        if device.id in self.iot_account.device_ids:
            return [TUYA_HA_SIGNAL_UPDATE_ENTITY]
        return None

    def get_add_device_signal_list(self, device_id: str) -> list[str] | None:
        if self.iot_account is None:
            return None
        if device_id in self.iot_account.device_ids:
            return [TUYA_DISCOVERY_NEW]
        return None

    def add_device_by_id(self, device_id: str):
        if self.iot_account is None:
            return None
        self.iot_account.device_manager.add_device_by_id(device_id)

    def on_mqtt_stop(self):
        if self.iot_account is None:
            return None
        self.iot_account.device_manager.mq.stop()
        self.iot_account.device_manager.ipc_manager.mq.stop()

    def on_post_setup(self):
        if self.iot_account is None:
            return None
        # Store the shared devices in the multi_manager's shared device list
        shared_devices = self.iot_account.device_manager.get_devices_from_sharing()
        for device in shared_devices.values():
            if device.id not in self.multi_manager.devices_shared:
                self.multi_manager.devices_shared[device.id] = device

    async def _safe_subscription_test(self, callback, *args) -> bool:
        """Run a best-effort OpenAPI subscription probe without ever failing setup.

        These probes only decide whether to raise a non-critical "not
        subscribed" warning. A slow relay call here used to hang setup long
        enough to be cancelled (asyncio.CancelledError), taking the whole
        entry down. It only bit accounts that actually own the probed device
        types (sockets, cameras), so it looked intermittent across hubs on
        the same install. Bound each probe with a timeout and swallow any
        error, returning True so no spurious issue is raised and setup
        always continues. A genuine task cancellation (shutdown) still
        propagates because CancelledError is a BaseException, not caught here.
        """
        try:
            return await asyncio.wait_for(
                XTEventLoopProtector.execute_out_of_event_loop_and_return(
                    callback, *args
                ),
                timeout=15,
            )
        except Exception as exc:  # noqa: BLE001 - probe is best-effort
            LOGGER.debug(
                "Subscription probe %s skipped (%s)",
                getattr(callback, "__name__", callback),
                exc,
            )
            return True

    async def on_loading_finalized(
        self,
        hass: HomeAssistant,
        config_entry: XTConfigEntry,
        multi_manager: MultiManager,
    ) -> None:
        if self.iot_account is None:
            return None
        if lock_device_id := multi_manager.get_general_property(
            XTMultiManagerProperties.LOCK_DEVICE_ID, None
        ):
            # Verify if we are subscribed to the lock service
            if device := multi_manager.device_map.get(lock_device_id, None):
                test_api = await self._safe_subscription_test(
                    self.iot_account.device_manager.test_lock_api_subscription,
                    device,
                )
                if not test_api:
                    self.multi_manager.raise_issue(
                        is_fixable=False,
                        severity=IssueSeverity.WARNING,
                        translation_key="tuya_iot_lock_not_subscribed",
                        translation_placeholders={
                            "name": DOMAIN,
                            "config_entry_id": config_entry.title
                            or "Config entry not found",
                        },
                        learn_more_url="https://github.com/azerty9971/xtend_tuya/blob/main/docs/configure_locks.md",
                    )
        if camera_device_id := multi_manager.get_general_property(
            XTMultiManagerProperties.CAMERA_DEVICE_ID, None
        ):
            # Verify if we are subscribed to the lock service
            if device := multi_manager.device_map.get(camera_device_id, None):
                test_api = await self._safe_subscription_test(
                    self.iot_account.device_manager.test_camera_api_subscription,
                    device,
                )
                if not test_api:
                    self.multi_manager.raise_issue(
                        is_fixable=False,
                        severity=IssueSeverity.WARNING,
                        translation_key="tuya_iot_camera_not_subscribed",
                        translation_placeholders={
                            "name": DOMAIN,
                            "config_entry_id": config_entry.title
                            or "Config entry not found",
                        },
                        learn_more_url="https://github.com/azerty9971/xtend_tuya/blob/main/docs/configure_cameras.md",
                    )

        if ir_hub_device_id := multi_manager.get_general_property(
            XTMultiManagerProperties.IR_DEVICE_ID, None
        ):
            # Verify if we are subscribed to the lock service
            if device := multi_manager.device_map.get(ir_hub_device_id, None):
                test_api = await self._safe_subscription_test(
                    self.iot_account.device_manager.test_ir_api_subscription,
                    device,
                )
                if not test_api:
                    self.multi_manager.raise_issue(
                        is_fixable=False,
                        severity=IssueSeverity.WARNING,
                        translation_key="tuya_iot_ir_not_subscribed",
                        translation_placeholders={
                            "name": DOMAIN,
                            "config_entry_id": config_entry.title
                            or "Config entry not found",
                        },
                        learn_more_url="https://github.com/azerty9971/xtend_tuya/blob/main/docs/configure_ir.md",
                    )

        if energy_sensor_entities := multi_manager.get_general_property(
            XTMultiManagerProperties.ENERGY_SENSOR, None
        ):
            # Verify if we are subscribed to the energy statistic service
            for device_id in energy_sensor_entities:
                if device := multi_manager.device_map.get(device_id, None):
                    test_api = await self._safe_subscription_test(
                        self.iot_account.device_manager.test_sensor_energy_statistic_api_subscription,
                        device,
                    )
                    if not test_api:
                        self.multi_manager.raise_issue(
                            is_fixable=False,
                            severity=IssueSeverity.WARNING,
                            translation_key="tuya_iot_sensor_energy_stat_not_subscribed",
                            translation_placeholders={
                                "name": DOMAIN,
                                "config_entry_id": config_entry.title
                                or "Config entry not found",
                            },
                            learn_more_url="https://github.com/azerty9971/xtend_tuya/blob/main/docs/configure_energy_sensor_statistics.md",
                        )
                break

    def get_ir_hub_information(self, device: XTDevice) -> XTIRHubInformation | None:
        if self.iot_account is None:
            return None
        return self.iot_account.device_manager.get_ir_hub_information(device)

    def send_ir_command(
        self,
        device: XTDevice,
        key: XTIRRemoteKeysInformation,
        remote: XTIRRemoteInformation,
        hub: XTIRHubInformation,
    ) -> bool:
        if self.iot_account is None:
            return False
        return self.iot_account.device_manager.send_ir_command(device, key, remote, hub)

    def get_ir_category_list(self, device: XTDevice) -> dict[int, str]:
        if self.iot_account is None:
            return {}
        return self.iot_account.device_manager.get_ir_category_list(device)

    def get_ir_brand_list(self, device: XTDevice, category_id: int) -> dict[int, str]:
        if self.iot_account is None:
            return {}
        return self.iot_account.device_manager.get_ir_brand_list(device, category_id)

    def create_ir_device(
        self,
        device: XTDevice,
        remote_name: str,
        category_id: int,
        brand_id: int,
        brand_name: str,
    ) -> str | None:
        if self.iot_account is None:
            return None
        return self.iot_account.device_manager.create_ir_device(
            device, remote_name, category_id, brand_id, brand_name
        )

    def learn_ir_key(
        self,
        device: XTDevice,
        remote: XTIRRemoteInformation,
        hub: XTIRHubInformation,
        key: str,
        key_name: str,
        timeout: int | None = None,
    ) -> bool:
        if self.iot_account is None:
            return False
        return self.iot_account.device_manager.learn_ir_key(
            device, remote, hub, key, key_name, timeout
        )

    def delete_ir_key(
        self,
        device: XTDevice,
        key: XTIRRemoteKeysInformation,
        remote: XTIRRemoteInformation,
        hub: XTIRHubInformation,
    ) -> bool:
        if self.iot_account is None:
            return False
        return self.iot_account.device_manager.delete_ir_key(device, key, remote, hub)

    def get_platform_descriptors_to_merge(self, platform: Platform) -> Any:
        pass

    def send_command(
        self, device_id: str, command: dict[str, Any], reverse_filters: bool = False
    ) -> bool:
        class XTApiList(StrEnum):
            OPEN_API_REGULAR = "open_api_regular"
            PROPERTY_UPDATE = "property_update"

        api_priority_list: list[XTApiList] = []
        device = self.multi_manager.device_map.get(device_id)
        dpId: int | None = None
        if device is None or self.iot_account is None:
            return False
        command_code = command.get("code")
        command_value = command.get("value")

        if command_code is None or command_value is None:
            return False

        if dpId := self.multi_manager._read_dpId_from_code(command_code, device):
            use_open_api: bool = device.local_strategy[dpId].get("use_open_api", False)
            if use_open_api is False:
                if reverse_filters is False:
                    return False
            else:
                if reverse_filters is True:
                    return False
            property_update: bool = device.local_strategy[dpId].get(
                "property_update", False
            )
            if property_update:
                api_priority_list.append(XTApiList.PROPERTY_UPDATE)
                api_priority_list.append(XTApiList.OPEN_API_REGULAR)
            else:
                api_priority_list.append(XTApiList.OPEN_API_REGULAR)
                api_priority_list.append(XTApiList.PROPERTY_UPDATE)
        else:
            return False

        command_list: list = []
        for api_type in api_priority_list:
            try:
                match api_type:
                    case XTApiList.OPEN_API_REGULAR:
                        command_list = []
                        command_dict = {"code": command_code, "value": command_value}
                        command_list.append(command_dict)
                        self.multi_manager.device_watcher.report_message(
                            device_id,
                            f"Sending Open API regular command : {command_list}",
                            XTDeviceWatcherCategory.IOT_API,
                            device,
                            False,
                        )
                        self.iot_account.device_manager.send_commands(
                            device_id, command_list
                        )
                    case XTApiList.PROPERTY_UPDATE:
                        command_list = []
                        property_dict = {str(command_code): command_value}
                        command_list.append(property_dict)
                        self.multi_manager.device_watcher.report_message(
                            device_id,
                            f"Sending property command : {command_list}",
                            XTDeviceWatcherCategory.IOT_API,
                            device,
                            False,
                        )
                        self.iot_account.device_manager.send_property_update(
                            device_id, command_list
                        )

                # If the command fails, the caller returns an exception, so we assume it worked if we reach here
                return True
            except Exception as e:
                self.multi_manager.device_watcher.report_message(
                    device_id,
                    f"[IOT]Send {api_type} command failed, device id: {device_id}, command: {command_list}, exception: {e}",
                    XTDeviceWatcherCategory.IOT_API,
                )
        return False

    def get_device_consumption_statistics_by_day(
        self, device_id: str, start_day: str, end_day: str
    ) -> dict[str, dict[float, float]] | None:
        if self.iot_account is None:
            return None

        supported_codes = self.iot_account.device_manager.api.get(
            f"/v1.0/devices/{device_id}/all-statistic-type"
        )
        return_dict: dict[str, dict[float, float]] = {}
        for supported_code in supported_codes.get("result", []):
            stat_type = supported_code.get("stat_type")
            code = supported_code.get("code")
            # if stat_type != "sum":
            #    continue
            params = {
                "code": code,
                "start_day": start_day,
                "end_day": end_day,
                "stat_type": stat_type,
            }
            stat_result = self.iot_account.device_manager.api.get(
                f"/v1.0/devices/{device_id}/statistics/days", params
            )
            temp_dict: dict[str, str] = {}
            if result := stat_result.get("result", None):
                temp_dict = result.get("days", {})
                for day in copy.deepcopy(temp_dict):
                    if temp_dict[day] == "0.00":
                        del temp_dict[day]
                    else:
                        break
                for day in temp_dict:
                    if code not in return_dict:
                        return_dict[code] = {}
                    return_dict[code][
                        datetime.strptime(f"{day}12", "%Y%m%d%H").timestamp()
                    ] = round(float(temp_dict[day]), 5)
        return return_dict

    def get_device_consumption_statistics_by_hour(
        self, device_id: str, start_day_and_hour: str, end_day_and_hour: str
    ) -> dict[str, dict[float, float]] | None:
        if self.iot_account is None:
            return None

        supported_codes = self.iot_account.device_manager.api.get(
            f"/v1.0/devices/{device_id}/all-statistic-type"
        )
        return_dict: dict[str, dict[float, float]] = {}
        query_ranges: list[tuple[str, str]] = []
        start_day_and_hour_dt = datetime.strptime(start_day_and_hour, "%Y%m%d%H")
        end_day_and_hour_dt = datetime.strptime(end_day_and_hour, "%Y%m%d%H")
        while start_day_and_hour_dt < end_day_and_hour_dt:
            end_of_start_day = start_day_and_hour_dt.replace(hour=23)
            if end_of_start_day < end_day_and_hour_dt:
                query_ranges.append(
                    (
                        start_day_and_hour_dt.strftime("%Y%m%d%H"),
                        end_of_start_day.strftime("%Y%m%d%H"),
                    )
                )
                start_day_and_hour_dt = end_of_start_day.replace(hour=0) + timedelta(
                    days=1
                )
            else:
                query_ranges.append(
                    (
                        start_day_and_hour_dt.strftime("%Y%m%d%H"),
                        end_day_and_hour_dt.strftime("%Y%m%d%H"),
                    )
                )
                break
        for supported_code in supported_codes.get("result", []):
            stat_type = supported_code.get("stat_type")
            code = supported_code.get("code")
            # if stat_type != "sum":
            #    continue
            for start, end in query_ranges:
                params = {
                    "code": code,
                    "start_hour": start,
                    "end_hour": end,
                    "stat_type": stat_type,
                }
                stat_result = self.iot_account.device_manager.api.get(
                    f"/v1.0/devices/{device_id}/statistics/hours", params
                )
                temp_dict: dict[str, str] = {}
                if result := stat_result.get("result", None):
                    temp_dict = result.get("hours", {})
                    for day_and_hour in copy.deepcopy(temp_dict):
                        if temp_dict[day_and_hour] == "0.00":
                            del temp_dict[day_and_hour]
                        else:
                            break
                    for day_and_hour in temp_dict:
                        if code not in return_dict:
                            return_dict[code] = {}
                        return_dict[code][
                            datetime.strptime(day_and_hour, "%Y%m%d%H").timestamp()
                        ] = round(float(temp_dict[day_and_hour]), 5)
        return return_dict

    def convert_to_xt_device(
        self, device: Any, device_source_priority: XTDeviceSourcePriority | None = None
    ) -> XTDevice:
        # Nothing to do, tuya_iot initializes XTDevice by default...
        if isinstance(device, XTDevice):
            device.device_source_priority = device_source_priority
        return device

    def send_lock_unlock_command(
        self,
        device: XTDevice,
        lock: bool,
        force_unlock_mechanism: XTLockingMechanism = XTLockingMechanism.AUTO,
    ) -> bool:
        if self.iot_account is None:
            return False
        return self.iot_account.device_manager.send_lock_unlock_command(
            device, lock, force_unlock_mechanism
        )

    def call_door_operate(
        self, device: XTDevice, open: str | bool, api: XTIOTOpenAPI | None = None
    ) -> bool:
        if self.iot_account is None or api is None:
            return False
        return self.iot_account.device_manager.call_door_operate(device, open, api)

    def call_door_open(
        self, device: XTDevice, api: XTIOTOpenAPI | None = None
    ) -> bool:
        if self.iot_account is None or api is None:
            return False
        return self.iot_account.device_manager.call_door_open(device, api)

    def get_door_lock_password_ticket(
        self, device: XTDevice, api: XTIOTOpenAPI | None = None
    ) -> str | None:
        if self.iot_account is None:
            return None
        return self.iot_account.device_manager.get_door_lock_password_ticket(device, api)

    def create_temporary_password(
        self,
        device: XTDevice,
        password: str,
        name: str | None = None,
        effective_time: int | None = None,
        invalid_time: int | None = None,
        api: XTIOTOpenAPI | None = None,
    ) -> dict[str, Any] | None:
        if self.iot_account is None:
            return None
        return self.iot_account.device_manager.create_temporary_password(
            device, password, name, effective_time, invalid_time, api
        )

    def get_dynamic_password(
        self, device: XTDevice, api: XTIOTOpenAPI | None = None
    ) -> dict[str, Any] | None:
        if self.iot_account is None:
            return None
        return self.iot_account.device_manager.get_dynamic_password(device, api)

    def get_temporary_passwords(
        self, device: XTDevice, api: XTIOTOpenAPI | None = None
    ) -> list[dict[str, Any]]:
        if self.iot_account is None:
            return []
        return self.iot_account.device_manager.get_temporary_passwords(device, api)

    def delete_temporary_password(
        self,
        device: XTDevice,
        password_id: int | str,
        api: XTIOTOpenAPI | None = None,
    ) -> dict[str, Any]:
        if self.iot_account is None:
            return {"success": False, "error": "No IoT account available"}
        return self.iot_account.device_manager.delete_temporary_password(device, password_id, api)


    def call_api(
        self, method: str, url: str, payload: str | None
    ) -> dict[str, Any] | None:
        if self.iot_account is None:
            return None
        params: dict[str, Any] | None = None
        if payload:
            params = json.loads(payload)
        match method:
            case "GET":
                return self.iot_account.device_manager.api.get(url, params)
            case "POST":
                return self.iot_account.device_manager.api.post(url, params)
            case "DELETE":
                return self.iot_account.device_manager.api.delete(url, params)
        return None

    def get_webrtc_sdp_answer(
        self,
        device_id: str,
        session_id: str,
        sdp_offer: str,
        requested_quality: XTWebRTCStreamQuality,
    ) -> str | None:
        if self.iot_account is None:
            return None
        return (
            self.iot_account.device_manager.ipc_manager.webrtc_manager.get_sdp_answer(
                device_id,
                session_id,
                sdp_offer,
                requested_quality,
            )
        )

    def get_webrtc_ice_servers(
        self, device_id: str, session_id: str | None, format: str, hass: HomeAssistant
    ) -> str | None:
        if self.iot_account is None:
            return None
        return hass.async_create_task(
            self.iot_account.device_manager.ipc_manager.webrtc_manager.async_get_ice_servers(
                device_id, session_id, format, hass
            )
        ).result()

    async def async_get_webrtc_ice_servers(
        self, device: XTDevice, format: str, hass: HomeAssistant
    ) -> tuple[str, dict] | None:
        if self.iot_account is None:
            return None
        return await XTEventLoopProtector.execute_out_of_event_loop_and_return(
            self.iot_account.device_manager.ipc_manager.webrtc_manager.get_ice_servers,
            device.id,
            None,
            format,
        )

    def get_webrtc_exchange_debug(self, session_id: str) -> str | None:
        if self.iot_account is None:
            return None
        session = self.iot_account.device_manager.ipc_manager.webrtc_manager.get_webrtc_session(
            session_id
        )
        if session is not None:
            return f"{session}"
        return None

    def delete_webrtc_session(self, device_id: str, session_id: str) -> str | None:
        if self.iot_account is None:
            return None
        return self.iot_account.device_manager.ipc_manager.webrtc_manager.delete_webrtc_session(
            device_id, session_id
        )

    def send_webrtc_trickle_ice(
        self, device_id: str, session_id: str, candidate: str
    ) -> str | None:
        if self.iot_account is None:
            return None
        return self.iot_account.device_manager.ipc_manager.webrtc_manager.send_webrtc_trickle_ice(
            device_id, session_id, candidate
        )

    async def async_handle_async_webrtc_offer(
        self,
        offer_sdp: str,
        session_id: str,
        send_message: WebRTCSendMessage,
        device: XTDevice,
        hass: HomeAssistant,
        stream_quality: XTWebRTCStreamQuality,
    ) -> None:
        if self.iot_account is None:
            return None
        await self.iot_account.device_manager.ipc_manager.webrtc_manager.async_handle_async_webrtc_offer(
            offer_sdp,
            session_id,
            send_message,
            device,
            hass,
            stream_quality,
        )

    async def async_on_webrtc_candidate(
        self, session_id: str, candidate: RTCIceCandidateInit, device: XTDevice
    ) -> None:
        if self.iot_account is None:
            return None
        return await self.iot_account.device_manager.ipc_manager.webrtc_manager.async_on_webrtc_candidate(
            session_id, candidate, device
        )

    def on_webrtc_candidate(
        self, session_id: str, candidate: RTCIceCandidateInit, device: XTDevice
    ) -> None:
        if self.iot_account is None:
            return None
        XTEventLoopProtector.execute_out_of_event_loop(
            self.iot_account.device_manager.ipc_manager.webrtc_manager.on_webrtc_candidate,
            session_id,
            candidate,
            device,
        )

    def on_webrtc_close_session(self, session_id: str, device: XTDevice) -> None:
        if self.iot_account is None:
            return None
        XTEventLoopProtector.execute_out_of_event_loop(
            self.iot_account.device_manager.ipc_manager.webrtc_manager.on_webrtc_close_session,
            session_id,
            device,
        )

    def set_webrtc_resolution(
        self, session_id: str, resolution: XTWebRTCStreamQuality, device: XTDevice
    ) -> None:
        if self.iot_account is None:
            return None
        XTEventLoopProtector.execute_out_of_event_loop(
            self.iot_account.device_manager.ipc_manager.webrtc_manager.set_resolution,
            session_id,
            resolution,
            device,
        )
