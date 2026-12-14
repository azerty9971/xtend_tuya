"""Support for Tuya Smart devices."""

from __future__ import annotations
import logging
import asyncio
from datetime import datetime
import requests
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import (
    DeviceEntryDisabler,
)
from .const import (
    DOMAIN,
    DOMAIN_ORIG,
    PLATFORMS,
    LOGGER,
    XTDeviceWatcherSpecialDevice,
    XTDeviceWatcherCategory,
)
from .multi_manager.multi_manager import (
    MultiManager,
    XTConfigEntry,
)
from .multi_manager.shared.shared_classes import (
    HomeAssistantXTData,
)
from .multi_manager.shared.threading import (
    XTEventLoopProtector,
    XTConcurrencyManager,
)
from .util import get_config_entry_runtime_data, is_device_in_domain_device_maps
from .multi_manager.shared.services.services import (
    ServiceManager,
)
from .entity import (
    XTEntity,
)
from .multi_manager.shared.tuya_patches.tuya_patches import (
    XTTuyaPatcher,
)
import socket

# save the original DNS lookup function
_original_getaddrinfo = socket.getaddrinfo

def _getaddrinfo_ipv4_only(host, port, family=0, type=0, proto=0, flags=0):
    """
    IPv6 sniper: If the request is going to a tuya server,
    force it to use IPv4 (AF_INET) to prevent IPv6 timeout
    """
    tuya_hosts = [
        "apigw.iotbing.com",
        "apigw-sg.iotbing.com",
        "apigw.tuyaeu.com",
        "apigw.tuyaus.com",
        "openapi.tuyaus.com",
        "openapi.tuyacn.com",
        "openapi.tuyaeu.com",
        "openapi.tuyain.com",
        "openapi-sg.iotbing.com",
        "openapi-ueaz.tuyaus.com",
        "openapi-weaz.tuyaeu.com",
        "m1-sg.iotbing.com",
        "m1.tuyaeu.com",
        "m1.tuyaus.com",
        "m1.tuyacn.com",
    ]
    if host and host in tuya_hosts:
        return _original_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
    # else:
    #     LOGGER.warning(f"_getaddrinfo_ipv4_only: {host=} {port=} {family=} {type=} {proto=} {flags=}")
    return _original_getaddrinfo(host, port, family, type, proto, flags)

# Replace the global function with the sniper
socket.getaddrinfo = _getaddrinfo_ipv4_only


# Suppress logs from the library, it logs unneeded on error
logging.getLogger("tuya_sharing").setLevel(logging.CRITICAL)


async def update_listener(hass: HomeAssistant, entry: XTConfigEntry):
    """Handle options update."""
    hass.config_entries.async_schedule_reload(entry.entry_id)


# async def async_setup_entry(hass: HomeAssistant, entry: XTConfigEntry) -> bool:
# return await profile_async_method(async_setup_entry2(hass=hass, entry=entry))


async def async_setup_entry(hass: HomeAssistant, entry: XTConfigEntry) -> bool:
    """Async setup hass config entry."""
    XTEventLoopProtector.hass = hass
    XTConcurrencyManager.hass = hass
    XTTuyaPatcher.patch_tuya_code()
    start_time = datetime.now()
    last_time = start_time
    multi_manager = MultiManager(hass, entry)
    service_manager = ServiceManager(multi_manager=multi_manager)
    last_time = datetime.now()
    await multi_manager.setup_entry()
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for setup_entry",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    # Get all devices from Tuya
    last_time = datetime.now()
    try:
        await multi_manager.mm_update_device_cache()
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as err:
        # setup_entry already started the MQTT clients and the watchdog. Stop them,
        # otherwise each retry would leave another set running.
        # Like in async_unload_entry, don't call unload(): it revokes the session.
        await XTEventLoopProtector.execute_out_of_event_loop_and_return(
            multi_manager.mq.stop
        )
        multi_manager.remove_device_listeners()
        raise ConfigEntryNotReady(
            f"Network error while loading the Tuya devices: {err}"
        ) from err
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for update_device_cache",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    # Connection is successful, store the manager & listener
    entry.runtime_data = HomeAssistantXTData(
        multi_manager=multi_manager,
        listener=multi_manager.multi_device_listener,
        service_manager=service_manager,
    )

    # Cleanup device registry
    last_time = datetime.now()
    XTEventLoopProtector.execute_out_of_event_loop(
        cleanup_device_registry, hass, multi_manager, entry
    )
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for cleanup_device_registry",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    # Register known device IDs
    last_time = datetime.now()
    device_registry = dr.async_get(hass)
    aggregated_device_map = multi_manager.device_map
    for device in aggregated_device_map.values():
        XTEntity.mark_overriden_entities_as_disabled(hass, device)
        XTEntity.register_current_entities_as_handled_dpcode(hass, device)
        multi_manager.virtual_state_handler.apply_init_virtual_states(device)
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for device id registration",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    last_time = datetime.now()
    for device in aggregated_device_map.values():
        domain_identifiers: list = multi_manager.get_domain_identifiers_of_device(
            device.id
        )
        identifiers: set[tuple[str, str]] = set()
        if device_registry.async_get_devices(identifiers={(DOMAIN_ORIG, device.id)}):
            identifiers.add((DOMAIN_ORIG, device.id))

        for domain_identifier in domain_identifiers:
            identifiers.add((domain_identifier, device.id))
        device_entry = device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers=identifiers,
            manufacturer="Tuya",
            name=device.name,
            model=f"{device.product_name} (unsupported)",
        )
        # Enable the device if it was disabled by the integration
        if (
            device_entry.disabled_by is not None
            and device_entry.disabled_by != DeviceEntryDisabler.USER
        ):
            device_registry.async_update_device(
                device_entry.id,
                disabled_by=None,
            )
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for create device",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    last_time = datetime.now()
    await multi_manager.setup_entity_parsers()
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for setup_entity_parsers",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    last_time = datetime.now()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for async_forward_entry_setups",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    # If the device does not register any entities, the device does not need to subscribe
    # So the subscription is here
    last_time = datetime.now()
    await XTEventLoopProtector.execute_out_of_event_loop_and_return(
        multi_manager.refresh_mq
    )
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for refresh_mq",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    last_time = datetime.now()
    service_manager.register_services()
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for register_services",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    last_time = datetime.now()
    XTEventLoopProtector.execute_out_of_event_loop(
        cleanup_duplicated_devices, hass, entry
    )
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for cleanup_duplicated_devices",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    last_time = datetime.now()
    await multi_manager.on_loading_finalized(hass, entry)
    multi_manager.device_watcher.report_message(
        XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
        f"Xtended Tuya {entry.title} {datetime.now() - last_time} for on_loading_finalized",
        XTDeviceWatcherCategory.XT_PERFORMANCE,
        None,
        False,
    )

    #The code hereunder has been removed: 
    # reason is that you shouldn't instanciate a
    # device specific part for everyone (even those that don't have the device)
    # this will have to be reworked to only load alongside the device that uses it

    # Build the fdm5kw valve home/room map for this hub up front, decoupled
    # from entity spawn. Doing it lazily from a timer-registry entity meant
    # that any hub whose valves fell back to the bare "Valve" entity never
    # triggered the walk, leaving that whole hub without home/room names.
    # Each hub's token_info.uid is its own linked SmartLife account, so
    # walking per hub unions every account's homes into the shared
    # LOCATION_MAP. Fire-and-forget and fully guarded: fetching locations
    # must never block or break setup.
    # try:
    #     from .entity_parser.fdm5kw import location_service as _fdm5kw_location

    #     hass.async_create_task(
    #         _fdm5kw_location.async_ensure_scheduled(hass, multi_manager)
    #     )
    # except Exception:  # noqa: BLE001
    #     LOGGER.debug("fdm5kw: location bootstrap scheduling failed", exc_info=True)
    # multi_manager.device_watcher.report_message(
    #     XTDeviceWatcherSpecialDevice.NOT_LINKED_TO_A_DEVICE,
    #     f"Xtended Tuya {entry.title} loaded in {datetime.now() - start_time}",
    #     XTDeviceWatcherCategory.XT_PERFORMANCE,
    #     None,
    #     False,
    # )
    return True

async def cleanup_duplicated_devices(
    hass: HomeAssistant, current_entry: ConfigEntry
) -> None:
    if not is_config_entry_master(hass, DOMAIN, current_entry):
        return
    while not are_all_domain_config_loaded(hass, DOMAIN, current_entry):
        await asyncio.sleep(0.1)
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    duplicate_check_table: dict[str, list] = {}
    for device_entry in device_registry.devices:
        for item in device_entry.identifiers:
            if len(item) > 1:
                domain = item[0]
                device_id = item[1]
                if domain in [DOMAIN, DOMAIN_ORIG]:
                    if device_id not in duplicate_check_table:
                        duplicate_check_table[device_id] = []
                    if device_entry.id not in duplicate_check_table[device_id]:
                        duplicate_check_table[device_id].append(device_entry.id)
                    break
    for device_id in duplicate_check_table:
        remaining_devices = len(duplicate_check_table[device_id])
        if remaining_devices > 1:
            for hass_dev_id in duplicate_check_table[device_id]:
                if device_registry.async_get(hass_dev_id) is None:
                    continue
                if remaining_devices > 1:
                    hass_entities = er.async_entries_for_device(
                        entity_registry,
                        device_id=hass_dev_id,
                        include_disabled_entities=True,
                    )
                    if len(hass_entities) == 0:
                        remaining_devices = remaining_devices - 1
                        try:
                            device_registry.async_remove_device(hass_dev_id)
                        except Exception as e:
                            LOGGER.warning(
                                f"Failed to remove duplicate device {hass_dev_id}: {e}"
                            )
                else:
                    break


async def cleanup_device_registry(
    hass: HomeAssistant, multi_manager: MultiManager, current_entry: ConfigEntry
) -> None:
    """Remove deleted device registry entry if there are no remaining entities."""
    if not is_config_entry_master(hass, DOMAIN, current_entry):
        return
    while not are_all_domain_config_loaded(hass, DOMAIN_ORIG, None):
        await asyncio.sleep(0.1)
    while not are_all_domain_config_loaded(hass, DOMAIN, current_entry):
        await asyncio.sleep(0.1)
    device_registry = dr.async_get(hass)
    remove_queue: list[str] = []
    for device_entry in device_registry.devices:
        for item in device_entry.identifiers:
            if not is_device_in_domain_device_maps(
                hass, [DOMAIN_ORIG, DOMAIN], item, None, True
            ):
                if device_entry.id not in remove_queue:
                    remove_queue.append(device_entry.id)
                break
    for device_id in remove_queue:
        try:
            device_registry.async_remove_device(device_id)
        except Exception as e:
            LOGGER.warning(
                f"Failed to remove device {device_id} from registry: {e}"
            )


def are_all_domain_config_loaded(
    hass: HomeAssistant, domain: str, current_entry: ConfigEntry | None
) -> bool:
    config_entries = hass.config_entries.async_entries(domain, False, False)
    for config_entry in config_entries:
        if (
            current_entry is not None
            and config_entry.entry_id == current_entry.entry_id
        ):
            continue
        if config_entry.state == ConfigEntryState.SETUP_IN_PROGRESS:
            return False
    return True


def is_config_entry_master(
    hass: HomeAssistant, domain: str, current_entry: ConfigEntry
) -> bool:
    config_entries = hass.config_entries.async_entries(domain, False, False)
    for config_entry in config_entries:
        if config_entry.state != ConfigEntryState.LOADED:
            return config_entry.entry_id == current_entry.entry_id
    if len(config_entries) > 0:
        return config_entries[0].entry_id == current_entry.entry_id
    return False


async def async_unload_entry(hass: HomeAssistant, entry: XTConfigEntry) -> bool:
    """Unloading the Tuya platforms."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        tuya = entry.runtime_data
        if tuya.manager is not None:
            if tuya.manager.mq is not None:
                tuya.manager.mq.stop()
            tuya.manager.remove_device_listeners()
            # Intentionally NOT calling tuya.manager.unload() here.
            # Manager.unload() -> UserRepository.unload() POSTs to Tuya's
            # "/v1.0/m/token/terminal/expire" endpoint, which revokes this
            # terminal's session server-side. That is correct when the
            # config entry is actually being removed (see
            # async_remove_entry below, which still calls it), but
            # async_unload_entry also fires on every plain reload (options
            # change, HA restart, manual "Reload"). Calling the same
            # server-side logout there invalidates the stored
            # refresh_token, and a handful of reloads in a row leave the
            # account requiring a brand new QR login to recover
            # ("Authentication failed. Please re-authenticate.").
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: XTConfigEntry) -> None:
    """Remove a config entry.

    This will revoke the credentials from Tuya.
    """

    runtime_data = get_config_entry_runtime_data(hass, entry, DOMAIN)
    if runtime_data:
        await XTEventLoopProtector.execute_out_of_event_loop_and_return(
            runtime_data.device_manager.unload
        )
