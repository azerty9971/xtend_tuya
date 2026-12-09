"""Support for Tuya select."""

from __future__ import annotations
from typing import Any, cast, Self
from dataclasses import dataclass
from tuya_device_handlers.definition.select import (
    SelectDefinition,
    get_default_definition,
)
from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from .util import (
    restrict_descriptor_category,
)
from .multi_manager.multi_manager import (
    XTConfigEntry,
    MultiManager,
    XTDevice,
)
from .const import (
    CROSS_CATEGORY_DEVICE_DESCRIPTOR,
    DOMAIN_ORIG,
    TUYA_DISCOVERY_NEW,
    XTDPCode,
    XTMultiManagerPostSetupCallbackPriority,
    LOGGER,  # noqa: F401
)
from .entity import (
    XTEntity,
    XTEntityDescriptorManager,
)
from .ha_tuya_integration.tuya_integration_imports import (
    TuyaSelectEntity,
    TuyaSelectEntityDescription,
    TuyaCustomerDevice,
    TuyaDPCodeTypeInformationWrapper,
    TuyaEnumTypeInformation,
)
from .light_scene_codec import (
    LIGHT_SCENE_CATEGORIES,
    SceneLibrary,
    load_scene_library,
    store_scene_library,
)

class XTEnumWithFixedValuesTypeInformation(TuyaEnumTypeInformation):

    @classmethod
    def _from_json(
        cls,
        dpcode: str,
        type_data: str,
        *,
        report_type: str | None,
    ) -> Self | None:
        """Load JSON string and return an EnumTypeInformation object."""
        return cls(
            dpcode=dpcode,
            type_data=type_data,
            report_type=report_type,
            range=[],
        )

    @classmethod
    def find_dpcode(
        cls,
        device: TuyaCustomerDevice,
        dpcodes: str | tuple[str, ...] | None,
        *,
        prefer_function: bool = False,
    ) -> Self | None:
        """Find type information for a matching DP code."""
        if dpcodes is None:
            return None

        if not isinstance(dpcodes, tuple):
            dpcodes = (dpcodes,)

        lookup_tuple = (
            (device.function, device.status_range)
            if prefer_function
            else (device.status_range, device.function)
        )

        for dpcode in dpcodes:
            report_type = (
                status_range.report_type
                if (status_range := device.status_range.get(dpcode))
                else None
            )
            type_cls = cls
            for device_specs in lookup_tuple:
                if dpcode in device_specs:
                    if type_information := type_cls._from_json(  # noqa: SLF001
                            dpcode=dpcode,
                            type_data="{}",
                            report_type=report_type,
                        ):
                        return type_information
        return None

class XTDPCodeEnumWrapperWithFixedOptions[T = str](TuyaDPCodeTypeInformationWrapper[XTEnumWithFixedValuesTypeInformation, T, T]):
    _DPTYPE = XTEnumWithFixedValuesTypeInformation
    options: list[str]
    
    def __init__(
        self, dpcode: str, type_information: XTEnumWithFixedValuesTypeInformation
    ) -> None:
        """Init DPCodeEnumWrapper."""
        super().__init__(dpcode, type_information)

    def set_fixed_options(self, options: list[str]):
        self.options = options
        self.type_information.range = options

def xt_get_default_definition(
    device: TuyaCustomerDevice,
    description: TuyaSelectEntityDescription,
) -> SelectDefinition | None:
    if isinstance(description, XTLightSceneSelectEntityDescription):
        # The scene DP is a raw value, not an enum: the definition only tells
        # the discovery that the device has the DP, the entity doesn't use it
        if wrapper := XTDPCodeEnumWrapperWithFixedOptions.find_dpcode(device=device, dpcodes=description.key, prefer_function=True):
            wrapper.set_fixed_options([])
            return SelectDefinition(select_wrapper=wrapper)
        return None
    definition = get_default_definition(device=device, dpcode=description.key)
    if definition is None and description.options is not None:
        if wrapper := XTDPCodeEnumWrapperWithFixedOptions.find_dpcode(device=device, dpcodes=description.key, prefer_function=True):
            wrapper.set_fixed_options(description.options)
            return SelectDefinition(select_wrapper=wrapper)
    return definition


@dataclass(frozen=True)
class XTSelectEntityDescription(TuyaSelectEntityDescription):
    """Describe an Tuya select entity."""

    # Custom options
    options: list[str] | None = None

    # duplicate the entity if handled by another integration
    ignore_other_dp_code_handler: bool = False

    dont_send_to_cloud: bool = False

    def get_entity_instance(
        self,
        device: XTDevice,
        device_manager: MultiManager,
        description: XTSelectEntityDescription,
        definition: SelectDefinition,
    ) -> XTSelectEntity:
        return XTSelectEntity(
            device=device,
            device_manager=device_manager,
            description=XTSelectEntityDescription(**description.__dict__),
            definition=definition,
        )


@dataclass(frozen=True)
class XTLightSceneSelectEntityDescription(XTSelectEntityDescription):
    """Describe the scene select of a pixel light (dreamlight_scene_mode)."""

    def get_entity_instance(  # type: ignore
        self,
        device: XTDevice,
        device_manager: MultiManager,
        description: XTSelectEntityDescription,
        definition: SelectDefinition,
    ) -> XTLightSceneSelectEntity:
        return XTLightSceneSelectEntity(
            device=device,
            device_manager=device_manager,
            description=XTLightSceneSelectEntityDescription(**description.__dict__),
        )


LIGHT_SCENE_SELECTS: tuple[XTSelectEntityDescription, ...] = (
    XTLightSceneSelectEntityDescription(
        key=XTDPCode.DREAMLIGHT_SCENE_MODE,
        translation_key="light_scene",
        icon="mdi:palette",
    ),
)

TEMPERATURE_SELECTS: tuple[XTSelectEntityDescription, ...] = (
    XTSelectEntityDescription(
        key=XTDPCode.TEMP_UNIT_CONVERT,
        translation_key="change_temp_unit",
        entity_category=EntityCategory.CONFIG,
    ),
    XTSelectEntityDescription(
        key=XTDPCode.TEMPCHANGER,
        translation_key="change_temp_unit",
        entity_category=EntityCategory.CONFIG,
    ),
)

# All descriptions can be found here. Mostly the Enum data types in the
# default instructions set of each category end up being a select.
# https://developer.tuya.com/en/docs/iot/standarddescription?id=K9i5ql6waswzq
SELECTS: dict[str, tuple[XTSelectEntityDescription, ...]] = {
    CROSS_CATEGORY_DEVICE_DESCRIPTOR: (),
    "cz": (
        XTSelectEntityDescription(
            key=XTDPCode.SOLAR_EN_TOTAL,
            translation_key="solar_en_total",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "dbl": (
        XTSelectEntityDescription(
            key=XTDPCode.COUNTDOWN_SET,
            translation_key="countdown",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.POWER_SET,
            translation_key="dbl_power_set",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.SOUND_MODE,
            translation_key="sound_mode",
            entity_category=EntityCategory.CONFIG,
        ),
        *TEMPERATURE_SELECTS,
    ),
    "dj": (
        XTSelectEntityDescription(
            key=XTDPCode.COLOR,
            translation_key="dj_color",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.MODE_CAP,
            translation_key="dj_mode",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "ggq": (
        XTSelectEntityDescription(
            key=XTDPCode.WEATHER_DELAY,
            translation_key="weather_delay",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.WATER_CONTROL,
            translation_key="water_control",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.TEMP_UNIT_CONVERT,
            translation_key="temp_unit_convert",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "gyd": (
        XTSelectEntityDescription(
            key=XTDPCode.DEVICE_MODE,
            translation_key="device_mode",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.CDS,
            translation_key="cds",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.PIR_SENSITIVITY,
            translation_key="pir_sensitivity",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "jtmspro": (
        XTSelectEntityDescription(
            key=XTDPCode.BEEP_VOLUME,
            translation_key="beep_volume",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.ALARM_VOLUME,
            translation_key="alarm_volume",
            entity_category=EntityCategory.CONFIG,
            entity_registry_enabled_default=False,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.SOUND_MODE,
            translation_key="sound_mode",
            entity_category=EntityCategory.CONFIG,
            entity_registry_enabled_default=False,
        ),
    ),
    "mk": (
        XTSelectEntityDescription(
            key=XTDPCode.DOORBELL_VOLUME,
            translation_key="doorbell_volume",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "MPPT": (
        XTSelectEntityDescription(
            key=XTDPCode.TEMPUNIT,
            translation_key="tempunit",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.UNIT2,
            translation_key="currency",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "ms_category": (
        XTSelectEntityDescription(
            key=XTDPCode.KEY_TONE,
            translation_key="key_tone",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "msp": (
        XTSelectEntityDescription(
            key=XTDPCode.CHOOSE_CAT_LITTER,
            translation_key="cat_litter_type",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.WORK_MODE,
            translation_key="cat_litter_box_work_mode",
            entity_category=EntityCategory.CONFIG,
        ),
        # Ti+ / DOEL ti+TpCTbt-01: weight unit selector
        XTSelectEntityDescription(
            key=XTDPCode.UNIT_SWITCH,
            translation_key="unit_switch",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "mzj": (*TEMPERATURE_SELECTS,),
    "qccdz": (
        XTSelectEntityDescription(
            key=XTDPCode.WORK_MODE,
            translation_key="qccdz_work_mode",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.CHARGINGOPERATION,
            translation_key="qccdz_chargingoperation",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    # Smart water valve
    "sfkzq": (
        XTSelectEntityDescription(
            key=XTDPCode.WORK_STATE,
            translation_key="sfkzq_work_state",
            entity_category=EntityCategory.CONFIG,
        ),
        XTSelectEntityDescription(
            key=XTDPCode.TEMP_UNIT,
            translation_key="temperature_unit",
            entity_category=EntityCategory.CONFIG,
            options=["1", "2"],
        ),
        XTSelectEntityDescription(
            key=XTDPCode.CAPACITY_UNIT,
            translation_key="volume_unit",
            entity_category=EntityCategory.CONFIG,
            options=["L", "Gal"],
        ),
    ),
    "wk": (*TEMPERATURE_SELECTS,),
    "xfj": (
        XTSelectEntityDescription(
            key=XTDPCode.MODE,
            translation_key="xfj_mode",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    "zwjcy": (*TEMPERATURE_SELECTS,),
}

# Lock duplicates
SELECTS["videolock"] = SELECTS["jtmspro"]
SELECTS["jtmsbh"] = SELECTS["jtmspro"]

# Pixel light scenes, only added to the devices reporting the scene DP
for _category in LIGHT_SCENE_CATEGORIES:
    SELECTS[_category] = (*SELECTS.get(_category, ()), *LIGHT_SCENE_SELECTS)


async def async_setup_entry(
    hass: HomeAssistant, entry: XTConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up Tuya select dynamically through Tuya discovery."""
    hass_data = entry.runtime_data
    this_platform = Platform.SELECT

    if entry.runtime_data.multi_manager is None or hass_data.manager is None:
        return

    supported_descriptors, externally_managed_descriptors = cast(
        tuple[
            dict[str, tuple[XTSelectEntityDescription, ...]],
            dict[str, tuple[XTSelectEntityDescription, ...]],
        ],
        XTEntityDescriptorManager.get_platform_descriptors(
            SELECTS,
            entry.runtime_data.multi_manager,
            XTSelectEntityDescription,
            this_platform,
        ),
    )

    @callback
    def async_add_generic_entities(device_map) -> None:
        if hass_data.manager is None:
            return
        entities: list[XTSelectEntity] = []
        device_ids = [*device_map]
        for device_id in device_ids:
            if device := hass_data.manager.device_map.get(device_id):
                generic_dpcodes = XTEntity.get_generic_dpcodes_for_this_platform(
                    device, this_platform
                )
                for dpcode in generic_dpcodes:
                    description = XTSelectEntityDescription(
                        key=dpcode,
                        translation_key="xt_generic_select",
                        translation_placeholders={
                            "name": XTEntity.get_human_name(dpcode)
                        },
                        entity_registry_enabled_default=False,
                        entity_registry_visible_default=False,
                    )
                    if definition := xt_get_default_definition(device, description):
                        entities.append(
                            XTSelectEntity.get_entity_instance(
                                description=description,
                                device=device,
                                device_manager=hass_data.manager,
                                definition=definition,
                            )
                        )
        async_add_entities(entities)

    @callback
    def async_discover_device(device_map, restrict_dpcode: str | None = None) -> None:
        """Discover and add a discovered Tuya select."""
        if hass_data.manager is None:
            return
        entities: list[XTSelectEntity] = []
        device_ids = [*device_map]
        for device_id in device_ids:
            if device := hass_data.manager.device_map.get(device_id):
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
                            tuple[XTSelectEntityDescription, ...],
                            restrict_descriptor_category(
                                category_descriptions, [restrict_dpcode]
                            ),
                        )
                    entities.extend(
                        XTSelectEntity.get_entity_instance(
                            description=description,
                            device=device,
                            device_manager=hass_data.manager,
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
                                    device, description
                                )
                            )
                        )
                    )
                    entities.extend(
                        XTSelectEntity.get_entity_instance(
                            description=description,
                            device=device,
                            device_manager=hass_data.manager,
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
                                    device, description
                                )
                            )
                        )
                    )

        async_add_entities(entities)
        if restrict_dpcode is None:
            hass_data.manager.add_post_setup_callback(
                XTMultiManagerPostSetupCallbackPriority.PRIORITY900,
                async_add_generic_entities,
                device_map,
            )

    hass_data.manager.register_device_descriptors(this_platform, supported_descriptors)
    async_discover_device([*hass_data.manager.device_map])

    entry.async_on_unload(
        async_dispatcher_connect(hass, TUYA_DISCOVERY_NEW, async_discover_device)
    )


class XTSelectEntity(XTEntity, TuyaSelectEntity):
    """XT Select Entity."""

    def __init__(
        self,
        device: XTDevice,
        device_manager: MultiManager,
        description: XTSelectEntityDescription,
        definition: SelectDefinition,
    ) -> None:
        """Init XT select."""
        super(XTSelectEntity, self).__init__(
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

        # Use custom options
        if description.options is not None:
            for option in description.options:
                if option not in self._attr_options:
                    self._attr_options.append(option)

    @staticmethod
    def get_entity_instance(
        description: XTSelectEntityDescription,
        device: XTDevice,
        device_manager: MultiManager,
        definition: SelectDefinition,
    ) -> XTSelectEntity:
        if hasattr(description, "get_entity_instance") and callable(
            getattr(description, "get_entity_instance")
        ):
            return description.get_entity_instance(
                device=device,
                device_manager=device_manager,
                description=description,
                definition=definition,
            )
        return XTSelectEntity(
            device=device,
            device_manager=device_manager,
            description=XTSelectEntityDescription(**description.__dict__),
            definition=definition,
        )

    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        if hasattr(self.entity_description, "dont_send_to_cloud") and self.entity_description.dont_send_to_cloud:  # type: ignore
            self.device.status[self.entity_description.key] = option
            self.device_manager.multi_device_listener.update_device(
                self.device, [self.entity_description.key]
            )
        else:
            await super().async_select_option(option)


class XTLightSceneSelectEntity(XTEntity, SelectEntity):  # type: ignore
    """Scene select of a pixel light.

    The scene DP holds one whole scene (see light_scene_codec), the options
    are the built-in scenes plus every scene the device has reported.
    """

    entity_description: XTLightSceneSelectEntityDescription

    def __init__(
        self,
        device: XTDevice,
        device_manager: MultiManager,
        description: XTLightSceneSelectEntityDescription,
    ) -> None:
        """Init XT light scene select."""
        super().__init__(
            device=device,
            device_manager=device_manager,
            description=description,
        )
        # Set explicitly so we don't depend on the TuyaEntity constructor
        # signature of the installed Home Assistant version.
        self._attr_unique_id = f"tuya.{device.id}{description.key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN_ORIG, device.id)})
        self.entity_description = description  # type: ignore
        self.device = device
        self.device_manager = device_manager
        self._dpcode = XTEntity._get_description_dpcode(description)

    def _get_library(self) -> SceneLibrary:
        """Return the scenes of the device, remembering the one it reports."""
        library = load_scene_library(self.device_manager, self.device.id, self._dpcode)
        if library.learn(self.device.status.get(self._dpcode)):
            store_scene_library(
                self.device_manager, self.device.id, self._dpcode, library
            )
            if self.hass is not None:
                self.hass.async_create_task(
                    self.device_manager.storage_manager.save_store()
                )
        return library

    @property
    def options(self) -> list[str]:  # type: ignore
        """Return the available scenes."""
        return self._get_library().options()

    @property
    def current_option(self) -> str | None:  # type: ignore
        """Return the scene held by the device."""
        return self._get_library().option_for(self.device.status.get(self._dpcode))

    async def async_select_option(self, option: str) -> None:
        """Play the selected scene."""
        payload = self._get_library().payload_for(option)
        if payload is None:
            raise ServiceValidationError(f"Unknown scene: {option}")
        commands: list[dict[str, Any]] = []
        work_mode = self.device.status.get(XTDPCode.WORK_MODE)
        if work_mode is not None and work_mode != "scene":
            # The scene is only shown while the light is in scene mode
            commands.append({"code": XTDPCode.WORK_MODE, "value": "scene"})
        commands.append({"code": self._dpcode, "value": payload})
        try:
            result = await self.hass.async_add_executor_job(
                self.device_manager.send_commands, self.device.id, commands
            )
        except Exception as err:
            raise HomeAssistantError(
                f"Failed to send {self._dpcode} to {self.device.name}: {err}"
            ) from err
        if result is False:
            raise HomeAssistantError(
                f"Failed to send {self._dpcode} to {self.device.name}"
            )
        # Optimistic update, the device confirms through MQTT afterwards
        self.device.status[self._dpcode] = payload
        self.async_write_ha_state()
