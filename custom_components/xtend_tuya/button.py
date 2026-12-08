"""Support for XT buttons."""

from __future__ import annotations
from typing import cast, Any, Self
from dataclasses import dataclass
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)

from tuya_device_handlers.definition.button import (
    ButtonDefinition,
    get_default_definition,
)

from .util import (
    restrict_descriptor_category,
    delete_all_device_entities,
)
from .multi_manager.multi_manager import (
    XTConfigEntry,
    MultiManager,
    XTDevice,
)
from .multi_manager.shared.threading import (
    XTEventLoopProtector,
)
from .const import (
    TUYA_DISCOVERY_NEW,
    XTDPCode,
    VirtualFunctions,
    XTMultiManagerPostSetupCallbackPriority,
    XTIRHubInformation,
    XTIRRemoteInformation,
    XTIRRemoteKeysInformation,
    XTMultiManagerProperties,
    XTDiscoverySource,
    LOGGER,  # noqa: F401
    IR_HUB_CATEGORY_LIST,
)
from .ha_tuya_integration.tuya_integration_imports import (
    TuyaButtonEntity,
    TuyaButtonEntityDescription,
    TuyaDPCodeBooleanWrapper,
    TuyaDPCodeWrapper,
    TuyaCustomerDevice,
    TuyaBooleanTypeInformation,
)
from .entity import (
    XTEntity,
    XTEntityDescriptorManager,
)

from .multi_manager.shared.data_entry.ir_device_data_entry import (
    XTDataEntryAddIRDevice,
    XTDataEntryAddIRDeviceKey,
    XTDataEntryManager,
)

XT_ELECTRICITY_DPCODES: list[XTDPCode] = [
    XTDPCode.ADD_ELE,
    XTDPCode.ADD_ELE_TODAY,
    XTDPCode.ADD_ELE_THIS_MONTH,
    XTDPCode.ADD_ELE_THIS_YEAR,
    XTDPCode.ADD_ELE2,
    XTDPCode.ADD_ELE2_TODAY,
    XTDPCode.ADD_ELE2_THIS_MONTH,
    XTDPCode.ADD_ELE2_THIS_YEAR,
    XTDPCode.XT_ADD_ELE,
    XTDPCode.XT_ADD_ELE_TODAY,
    XTDPCode.XT_ADD_ELE_THIS_MONTH,
    XTDPCode.XT_ADD_ELE_THIS_YEAR,
    XTDPCode.XT_ADD_ELE2,
    XTDPCode.XT_ADD_ELE2_TODAY,
    XTDPCode.XT_ADD_ELE2_THIS_MONTH,
    XTDPCode.XT_ADD_ELE2_THIS_YEAR,
    XTDPCode.ELECTRIC,
    XTDPCode.ELECTRIC_TODAY,
    XTDPCode.ELECTRIC_THIS_MONTH,
    XTDPCode.ELECTRIC_THIS_YEAR,
    XTDPCode.POWER_CONSUMPTION,
    XTDPCode.REVERSE_ENERGY_A,
    XTDPCode.REVERSE_ENERGY_B,
    XTDPCode.REVERSE_ENERGY_C,
    XTDPCode.REVERSE_ENERGY_T,
    XTDPCode.REVERSE_ENERGY_TOTAL,
    XTDPCode.TOTALENERGYCONSUMED,
    XTDPCode.TOTAL_FORWARD_ENERGY,
]


class XTVirtualButtonTypeInformation(TuyaBooleanTypeInformation):
    """XT Virtual Button Type Information."""

    @classmethod
    def find_dpcode(
        cls,
        device: TuyaCustomerDevice,
        dpcodes: str | tuple[str, ...] | None,
        *,
        prefer_function: bool = False,
    ) -> Self | None:
        """Find type information for a matching DP code available for this device."""
        dpcode = ""
        if isinstance(dpcodes, str):
            dpcode = dpcodes
        return cls._from_json(
            dpcode=dpcode,
            type_data="",
            report_type="",
        )


class XTVirtualButtonDPCodeWrapper(TuyaDPCodeBooleanWrapper):

    _DPTYPE = XTVirtualButtonTypeInformation

    def _convert_value_to_raw_value(
        self, device: TuyaCustomerDevice, value: Any
    ) -> Any:
        """Convert display value back to a raw device value.

        Base implementation does no validation, subclasses may override to provide
        specific validation.
        """
        return True  # Always send True to trigger the action

    @classmethod
    def find_dpcode(
        cls,
        device: TuyaCustomerDevice,
        dpcodes: str | tuple[str, ...] | None,
        *,
        prefer_function: bool = False,
    ) -> Self | None:
        """Find and return a DPCodeTypeInformationWrapper for the given DP codes."""
        if type_information := cls._DPTYPE.find_dpcode(
            device, dpcodes, prefer_function=prefer_function
        ):
            return cls(
                dpcode=type_information.dpcode,
                type_information=type_information,
            )
        return None


class XTIRActionDPCodeWrapper(TuyaDPCodeWrapper):
    """XT IR Action DPCode Wrapper."""

    def __init__(
        self,
        description: XTButtonEntityDescription,
        multi_manager: MultiManager,
        device: XTDevice,
    ) -> None:
        super().__init__(description.key)
        self.multi_manager = multi_manager
        self.description = description
        self.device = device
        self.button_press_handler: XTDataEntryManager | None = None
        if (
            self.description.is_ir_descriptor
            and self.description.ir_remote_information is not None
            and self.description.ir_hub_information is not None
        ):
            self.button_press_handler = XTDataEntryAddIRDeviceKey(
                source=XTDiscoverySource.SOURCE_ADD_IR_DEVICE_KEY,
                hass=multi_manager.hass,
                multi_manager=multi_manager,
                device=device,
                hub=self.description.ir_hub_information,
                remote=self.description.ir_remote_information,
            )
        elif (
            self.description.is_ir_descriptor
            and self.description.ir_hub_information is not None
        ):
            self.button_press_handler = XTDataEntryAddIRDevice(
                source=XTDiscoverySource.SOURCE_ADD_IR_DEVICE,
                hass=multi_manager.hass,
                multi_manager=multi_manager,
                device=device,
                hub=self.description.ir_hub_information,
            )

    def _convert_value_to_raw_value(
        self, device: TuyaCustomerDevice, value: bool
    ) -> Any:
        """Convert a Home Assistant value back to a raw device value."""
        return True  # Always send True to trigger the action

    def get_update_commands(  # pyright: ignore[reportIncompatibleMethodOverride]
        self,
        device: XTDevice,
        value: Any,
    ) -> list[dict[str, Any]]:
        if (
            self.description.is_ir_descriptor
            and self.description.ir_key_information is not None
            and self.description.ir_remote_information is not None
            and self.description.ir_hub_information is not None
        ):
            XTEventLoopProtector.execute_out_of_event_loop(
                self.multi_manager.send_ir_command,
                device,
                self.description.ir_key_information,
                self.description.ir_remote_information,
                self.description.ir_hub_information,
            )
        elif self.button_press_handler is not None:
            self.button_press_handler.fire_event()
        return []


class XTLockPasscodeActionDPCodeWrapper(TuyaDPCodeWrapper):
    """Wrapper for Lock Generate Dynamic Passcode virtual button."""

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__("generate_dynamic_passcode")
        self.hass = hass

    def _convert_value_to_raw_value(self, device: TuyaCustomerDevice, value: bool) -> Any:
        return True

    def get_update_commands(self, device: TuyaCustomerDevice, value: Any) -> list[dict[str, Any]]:
        LOGGER.info(f"[Tuya Lock Button] Generate Dynamic Passcode pressed for device {device.id}")
        async_dispatcher_send(self.hass, f"xtend_tuya_update_passcode_{device.id}")
        return []



@dataclass(frozen=True)
class XTButtonEntityDescription(TuyaButtonEntityDescription):
    virtual_function: VirtualFunctions | None = None
    vf_reset_state: list[XTDPCode] | None = None
    vf_history_import_dpcodes: list[XTDPCode] | None = None
    is_ir_descriptor: bool = False
    ir_hub_information: XTIRHubInformation | None = None
    ir_remote_information: XTIRRemoteInformation | None = None
    ir_key_information: XTIRRemoteKeysInformation | None = None

    # duplicate the entity if handled by another integration
    ignore_other_dp_code_handler: bool = False

    def get_entity_instance(
        self,
        device: XTDevice,
        device_manager: MultiManager,
        description: XTButtonEntityDescription,
        definition: ButtonDefinition,
    ) -> XTButtonEntity:
        return XTButtonEntity(
            device=device,
            device_manager=device_manager,
            description=XTButtonEntityDescription(**description.__dict__),
            definition=definition,
        )

CONSUMPTION_BUTTONS: tuple[XTButtonEntityDescription, ...] = (
    XTButtonEntityDescription(
        key=XTDPCode.XT_RESET_ADD_ELE,
        virtual_function=VirtualFunctions.FUNCTION_RESET_STATE,
        vf_reset_state=XT_ELECTRICITY_DPCODES,
        translation_key="xt_reset_add_ele",
        entity_category=EntityCategory.CONFIG,
    ),
    XTButtonEntityDescription(
        key=XTDPCode.XT_IMPORT_ELECTRICAL_HISTORY,
        virtual_function=VirtualFunctions.FUNCTION_IMPORT_ELECTRICAL_HISTORY,
        vf_history_import_dpcodes=XT_ELECTRICITY_DPCODES,
        translation_key="xt_import_electrical_history",
        entity_category=EntityCategory.CONFIG,
    ),
)

# All descriptions can be found here.
# https://developer.tuya.com/en/docs/iot/standarddescription?id=K9i5ql6waswzq
BUTTONS: dict[str, tuple[XTButtonEntityDescription, ...]] = {
    "jtmspro": (
        XTButtonEntityDescription(
            key=XTDPCode.MANUAL_LOCK,
            translation_key="manual_lock",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "kg": (*CONSUMPTION_BUTTONS,),
    "msp": (
        # Poopy Nano 2 / DOEL ti+TpCTbt-01: "clean" triggers a manual clean cycle
        XTButtonEntityDescription(
            key=XTDPCode.CLEAN,
            translation_key="manual_clean",
        ),
        # smart cat litter box 01C ZY: case-sensitive "Clean" (DP 101)
        XTButtonEntityDescription(
            key=XTDPCode.CLEAN_2,
            translation_key="manual_clean",
        ),
        # One-click cleanup action (momentary trigger)
        XTButtonEntityDescription(
            key=XTDPCode.CLEANING,
            translation_key="one_click_cleanup",
        ),
        XTButtonEntityDescription(
            key=XTDPCode.EMPTY,
            translation_key="empty_litter",
        ),
        XTButtonEntityDescription(
            key=XTDPCode.LEVEL_CAT_LITTER,
            translation_key="level_cat_litter",
        ),
        # ZEDAR K1200 / DOEL: "manual_clean" triggers a manual clean cycle
        XTButtonEntityDescription(
            key=XTDPCode.MANUAL_CLEAN,
            translation_key="manual_clean",
        ),
        XTButtonEntityDescription(
            key=XTDPCode.INDUCTION_CLEAN_2,
            translation_key="induction_clean",
        ),
        XTButtonEntityDescription(
            key=XTDPCode.BAG_CHANGE_MODE,
            translation_key="change_litter_bag",
        ),
        # ── Diagnostic ─────────────────────────────────────────────────────────────
        XTButtonEntityDescription(
            key=XTDPCode.FACTORY_RESET,
            translation_key="factory_reset",
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=False,
        ),
    ),
    "qccdz": (
        XTButtonEntityDescription(
            key=XTDPCode.CLEAR_ENERGY,
            translation_key="clear_energy",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    # Smart water valve
    "sfkzq": (
        XTButtonEntityDescription(
            key=XTDPCode.WATER_VOLUME_RESET,
            translation_key="watering_volume_reset",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "xfj": (
        XTButtonEntityDescription(
            key=XTDPCode.FILTER_RESET,
            translation_key="filter_reset",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
}

BUTTONS["cz"] = BUTTONS["kg"]
BUTTONS["wkcz"] = BUTTONS["kg"]
BUTTONS["dlq"] = BUTTONS["kg"]
BUTTONS["tdq"] = BUTTONS["kg"]
BUTTONS["pc"] = BUTTONS["kg"]
BUTTONS["aqcz"] = BUTTONS["kg"]

# Lock duplicates
BUTTONS["videolock"] = BUTTONS["jtmspro"]
BUTTONS["jtmsbh"] = BUTTONS["jtmspro"]


def xt_get_default_definition(
    device: XTDevice,
    description: XTButtonEntityDescription,
) -> ButtonDefinition | None:
    return get_default_definition(
        device=device,
        dpcode=description.key,
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: XTConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up Tuya buttons dynamically through Tuya discovery."""
    hass_data = entry.runtime_data
    this_platform = Platform.BUTTON

    if entry.runtime_data.multi_manager is None or hass_data.manager is None:
        return

    supported_descriptors, externally_managed_descriptors = cast(
        tuple[
            dict[str, tuple[XTButtonEntityDescription, ...]],
            dict[str, tuple[XTButtonEntityDescription, ...]],
        ],
        XTEntityDescriptorManager.get_platform_descriptors(
            BUTTONS,
            entry.runtime_data.multi_manager,
            XTButtonEntityDescription,
            this_platform,
        ),
    )

    @callback
    async def async_add_IR_entities(device_map) -> None:
        if hass_data.manager is None:
            return
        entities: list[XTButtonEntity] = []
        device_ids = [*device_map]
        for device_id in device_ids:
            if hub_device := hass_data.manager.device_map.get(device_id):
                if hub_device.category in IR_HUB_CATEGORY_LIST:
                    hub_information: XTIRHubInformation | None = (
                        await XTEventLoopProtector.execute_out_of_event_loop_and_return(
                            hass_data.manager.get_ir_hub_information, hub_device
                        )
                    )
                    if hub_information is None:
                        continue

                    # First, clean up the device and subdevices
                    entity_cleanup_device_ids: list[str] = [hub_information.device_id]
                    for remote_information in hub_information.remote_ids:
                        entity_cleanup_device_ids.append(remote_information.remote_id)
                    delete_all_device_entities(
                        hass, entity_cleanup_device_ids, this_platform
                    )

                    descriptor = XTButtonEntityDescription(
                        key="xt_add_ir_device",
                        translation_key="xt_add_ir_device",
                        is_ir_descriptor=True,
                        ir_hub_information=hub_information,
                        ir_remote_information=None,
                        ir_key_information=None,
                        entity_category=EntityCategory.CONFIG,
                        entity_registry_enabled_default=True,
                        entity_registry_visible_default=True,
                    )
                    button_wrapper = XTIRActionDPCodeWrapper(
                        descriptor, hass_data.manager, hub_device
                    )
                    entities.append(
                        XTButtonEntity.get_entity_instance(
                            device=hub_device,
                            device_manager=hass_data.manager,
                            description=descriptor,
                            definition=ButtonDefinition(
                                button_wrapper=button_wrapper,
                            ),
                        )
                    )

                    for remote_information in hub_information.remote_ids:
                        if remote_device := hass_data.manager.device_map.get(
                            remote_information.remote_id
                        ):
                            descriptor = XTButtonEntityDescription(
                                key="xt_add_ir_device_key",
                                translation_key="xt_add_ir_device_key",
                                is_ir_descriptor=True,
                                ir_hub_information=hub_information,
                                ir_remote_information=remote_information,
                                ir_key_information=None,
                                entity_category=EntityCategory.CONFIG,
                                entity_registry_enabled_default=True,
                                entity_registry_visible_default=True,
                            )
                            button_wrapper = XTIRActionDPCodeWrapper(
                                descriptor, hass_data.manager, hub_device
                            )
                            entities.append(
                                XTButtonEntity.get_entity_instance(
                                    device=remote_device,
                                    device_manager=hass_data.manager,
                                    description=descriptor,
                                    definition=ButtonDefinition(
                                        button_wrapper=button_wrapper,
                                    ),
                                )
                            )
                            for remote_key in remote_information.keys:
                                descriptor = XTButtonEntityDescription(
                                    key=f"xt_ir_key_{remote_key.key}",
                                    translation_key="xt_generic_button",
                                    translation_placeholders={
                                        "name": remote_key.key_name
                                    },
                                    is_ir_descriptor=True,
                                    ir_hub_information=hub_information,
                                    ir_remote_information=remote_information,
                                    ir_key_information=remote_key,
                                    entity_registry_enabled_default=True,
                                    entity_registry_visible_default=True,
                                )
                                button_wrapper = XTIRActionDPCodeWrapper(
                                    descriptor, hass_data.manager, hub_device
                                )
                                entities.append(
                                    XTButtonEntity.get_entity_instance(
                                        device=remote_device,
                                        device_manager=hass_data.manager,
                                        description=descriptor,
                                        definition=ButtonDefinition(
                                            button_wrapper=button_wrapper,
                                        ),
                                    )
                                )
        async_add_entities(entities)

    @callback
    def async_discover_device(device_map, restrict_dpcode: str | None = None) -> None:
        """Discover and add a discovered Tuya buttons."""
        if hass_data.manager is None:
            return
        entities: list[XTButtonEntity] = []
        device_ids = [*device_map]
        for device_id in device_ids:
            if device := hass_data.manager.device_map.get(device_id):
                is_lock = device.category in ("ms", "jtmspro", "videolock", "jtmsbh") or any(
                    dp in device.status for dp in ("lock_motor_state", "unlock_password", "unlock_method_create", "accessory_lock", "open_close")
                )
                if is_lock and restrict_dpcode is None:
                    desc = XTButtonEntityDescription(
                        key="generate_dynamic_passcode",
                        translation_key="generate_dynamic_passcode",
                        name="Generate Dynamic Passcode",
                        icon="mdi:shield-key-outline",
                    )
                    wrapper = XTLockPasscodeActionDPCodeWrapper(hass_data.manager.hass)
                    entities.append(
                        XTButtonEntity(
                            device=device,
                            device_manager=hass_data.manager,
                            description=desc,
                            definition=ButtonDefinition(button_wrapper=wrapper),
                        )
                    )

                if device.category in IR_HUB_CATEGORY_LIST:
                    hass_data.manager.set_general_property(
                        XTMultiManagerProperties.IR_DEVICE_ID, device.id
                    )
                if category_descriptions := XTEntityDescriptorManager.get_category_descriptors(
                    supported_descriptors, device.category
                ):
                    externally_managed_dpcodes = (
                        XTEntityDescriptorManager.get_category_keys(
                            externally_managed_descriptors.get(device.category)
                        )
                    )
                    if restrict_dpcode is not None:
                        category_descriptions = cast(
                            tuple[XTButtonEntityDescription, ...],
                            restrict_descriptor_category(
                                category_descriptions, [restrict_dpcode]
                            ),
                        )
                    entities.extend(
                        XTButtonEntity.get_entity_instance(
                            device=device,
                            device_manager=hass_data.manager,
                            description=description,
                            definition=definition,
                        )
                        for description in category_descriptions
                        if (
                            XTEntity.supports_description(
                                device,
                                this_platform,
                                description,
                                True,
                                externally_managed_dpcodes,
                            )
                            and (
                                definition := xt_get_default_definition(
                                    device=device,
                                    description=description,
                                )
                            )
                        )
                    )
                    entities.extend(
                        XTButtonEntity.get_entity_instance(
                            device=device,
                            device_manager=hass_data.manager,
                            description=description,
                            definition=definition,
                        )
                        for description in category_descriptions
                        if (
                            XTEntity.supports_description(
                                device,
                                this_platform,
                                description,
                                False,
                                externally_managed_dpcodes,
                            )
                            and (
                                definition := xt_get_default_definition(
                                    device=device,
                                    description=description,
                                )
                            )
                        )
                    )
                    for description in category_descriptions:
                        if (
                            hasattr(description, "vf_reset_state")
                            and description.vf_reset_state
                        ):
                            for reset_state in description.vf_reset_state:
                                if reset_state in device.status:
                                    if dpcode_wrapper := XTVirtualButtonDPCodeWrapper.find_dpcode(
                                        device,
                                        description.key,
                                        prefer_function=True,
                                    ):
                                        entities.append(
                                            XTButtonEntity.get_entity_instance(
                                                device=device,
                                                device_manager=hass_data.manager,
                                                description=description,
                                                definition=ButtonDefinition(
                                                    button_wrapper=dpcode_wrapper
                                                ),
                                            )
                                        )
                                    break
                    for description in category_descriptions:
                        if (
                            hasattr(description, "vf_history_import_dpcodes")
                            and description.vf_history_import_dpcodes
                        ):
                            for (
                                history_import_dpcode
                            ) in description.vf_history_import_dpcodes:
                                if history_import_dpcode in device.status:
                                    if dpcode_wrapper := XTVirtualButtonDPCodeWrapper.find_dpcode(
                                        device,
                                        description.key,
                                        prefer_function=True,
                                    ):
                                        entities.append(
                                            XTButtonEntity.get_entity_instance(
                                                device=device,
                                                device_manager=hass_data.manager,
                                                description=description,
                                                definition=ButtonDefinition(
                                                    button_wrapper=dpcode_wrapper
                                                ),
                                            )
                                        )
                                    break

        async_add_entities(entities)
        if restrict_dpcode is None:
            hass_data.manager.add_post_setup_callback(
                XTMultiManagerPostSetupCallbackPriority.PRIORITY900,
                async_add_IR_entities,
                device_map,
            )

    hass_data.manager.register_device_descriptors(this_platform, supported_descriptors)
    async_discover_device([*hass_data.manager.device_map])

    entry.async_on_unload(
        async_dispatcher_connect(hass, TUYA_DISCOVERY_NEW, async_discover_device)
    )


class XTButtonEntity(XTEntity, TuyaButtonEntity):
    """XT Button Device."""

    _entity_description: XTButtonEntityDescription

    def __init__(
        self,
        device: XTDevice,
        device_manager: MultiManager,
        description: XTButtonEntityDescription,
        definition: ButtonDefinition,
    ) -> None:
        """Init XT button."""
        super(XTButtonEntity, self).__init__(
            device=device,
            device_manager=device_manager,
            description=description,
            definition=definition,
        )
        super(XTEntity, self).__init__(
            device=device,
            device_manager=device_manager,  # type: ignore
            description=description,
            definition=definition,
        )
        self.device = device
        self.device_manager = device_manager
        self.entity_description = description
        self._entity_description = description

    @staticmethod
    def get_entity_instance(
        device: XTDevice,
        device_manager: MultiManager,
        description: XTButtonEntityDescription,
        definition: ButtonDefinition,
    ) -> XTButtonEntity:
        if hasattr(description, "get_entity_instance") and callable(
            getattr(description, "get_entity_instance")
        ):
            return description.get_entity_instance(
                device=device,
                device_manager=device_manager,
                description=description,
                definition=definition,
            )
        return XTButtonEntity(
            device=device,
            device_manager=device_manager,
            description=XTButtonEntityDescription(**description.__dict__),
            definition=definition,
        )


