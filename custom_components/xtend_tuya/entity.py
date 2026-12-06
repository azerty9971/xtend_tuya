from __future__ import annotations
from typing import cast, Any
from enum import StrEnum
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers import entity_registry as er, device_registry as dr
from homeassistant.helpers.entity_registry import (
    RegistryEntryDisabler,
)
from homeassistant.helpers.entity_platform import async_get_platforms
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from .const import (
    LOGGER,
    CROSS_CATEGORY_DEVICE_DESCRIPTOR,
    DOMAIN,
    DOMAIN_ORIG,
    FULLY_OVERRIDEN_PLATFORMS,
    DPCODE_PREFERED_DEVICE_CLASS,
)
import custom_components.xtend_tuya.multi_manager.shared.shared_classes as sc
import custom_components.xtend_tuya.multi_manager.multi_manager as mm
from .ha_tuya_integration.tuya_integration_imports import (
    TuyaEntity,
    TuyaDPType,
    TuyaDeviceWrapper,
    TuyaTypeInformation,
)


class XTEntityDescriptorManager:
    class XTEntityDescriptorType(StrEnum):
        DICT = "dict"
        LIST = "list"
        TUPLE = "tuple"
        SET = "set"
        ENTITY = "entity"
        STRING = "string"
        UNKNOWN = "unknown"

    entity_type = (type(EntityDescription(key="")), EntityDescription)

    @staticmethod
    def get_platform_descriptors(
        platform_descriptors: Any,
        multi_manager: mm.MultiManager,
        descriptor_type: type[Any] | None,
        platform: Platform | None,
        key_fields: list[str | tuple[str, ...]] = ["key"],
    ) -> tuple[Any, Any]:
        include_descriptors = platform_descriptors
        exclude_descriptors = XTEntityDescriptorManager.get_empty_descriptor(
            platform_descriptors
        )
        if platform is not None:
            for descriptors_to_add in multi_manager.get_platform_descriptors_to_merge(
                platform
            ):
                include_descriptors = XTEntityDescriptorManager.merge_descriptors(
                    include_descriptors, descriptors_to_add, key_fields, descriptor_type
                )
            for (
                descriptors_to_exclude
            ) in multi_manager.get_platform_descriptors_to_exclude(platform):
                exclude_descriptors = XTEntityDescriptorManager.merge_descriptors(
                    exclude_descriptors,
                    descriptors_to_exclude,
                    key_fields,
                    descriptor_type,
                )
        return include_descriptors, exclude_descriptors

    @staticmethod
    def get_category_descriptors(descriptor_dict: dict[str, Any], category: str) -> Any:
        if not descriptor_dict:
            return None

        if category in descriptor_dict:
            return descriptor_dict[category]
        if CROSS_CATEGORY_DEVICE_DESCRIPTOR in descriptor_dict:
            return descriptor_dict[CROSS_CATEGORY_DEVICE_DESCRIPTOR]

    @staticmethod
    def get_category_keys(
        category_content: Any, key_fields: list[str | tuple[str, ...]] = ["key"]
    ) -> list[str]:
        return_list: list[str] = []
        if not category_content:
            return return_list
        ref_type = XTEntityDescriptorManager._get_param_type(category_content)
        if (
            ref_type is XTEntityDescriptorManager.XTEntityDescriptorType.LIST
            or ref_type is XTEntityDescriptorManager.XTEntityDescriptorType.TUPLE
            or ref_type is XTEntityDescriptorManager.XTEntityDescriptorType.SET
        ):
            content_type = XTEntityDescriptorManager._get_param_type(
                category_content[0]
            )
            for descriptor in category_content:
                match content_type:
                    case XTEntityDescriptorManager.XTEntityDescriptorType.ENTITY:
                        entity = cast(EntityDescription, descriptor)
                        compound_key: str | None = (
                            XTEntityDescriptorManager.get_compound_key(
                                entity, key_fields
                            )
                        )
                        if compound_key is not None:
                            return_list.append(compound_key)
                    case XTEntityDescriptorManager.XTEntityDescriptorType.STRING:
                        return_list.append(descriptor)
        elif ref_type is XTEntityDescriptorManager.XTEntityDescriptorType.DICT:
            for category_key in category_content:
                return_list.append(category_key)
        elif ref_type is XTEntityDescriptorManager.XTEntityDescriptorType.ENTITY:
            entity = cast(EntityDescription, category_content)
            compound_key: str | None = XTEntityDescriptorManager.get_compound_key(
                entity, key_fields
            )
            if compound_key is not None:
                return_list.append(compound_key)
        return return_list

    @staticmethod
    def get_category_dict(
        category_content: Any,
        key_fields: list[str | tuple[str, ...]] = ["key"],
    ) -> dict[str, EntityDescription | None]:
        return_dict: dict[str, EntityDescription | None] = {}
        if not category_content:
            return return_dict
        ref_type = XTEntityDescriptorManager._get_param_type(category_content)
        if (
            ref_type is XTEntityDescriptorManager.XTEntityDescriptorType.LIST
            or ref_type is XTEntityDescriptorManager.XTEntityDescriptorType.TUPLE
            or ref_type is XTEntityDescriptorManager.XTEntityDescriptorType.SET
        ):
            content_type = XTEntityDescriptorManager._get_param_type(
                category_content[0]
            )
            for descriptor in category_content:
                match content_type:
                    case XTEntityDescriptorManager.XTEntityDescriptorType.ENTITY:
                        entity = cast(EntityDescription, descriptor)
                        compound_key: str | None = (
                            XTEntityDescriptorManager.get_compound_key(
                                entity, key_fields
                            )
                        )
                        if compound_key is not None:
                            return_dict[compound_key] = entity
                    case XTEntityDescriptorManager.XTEntityDescriptorType.STRING:
                        return_dict[descriptor] = None
        elif ref_type is XTEntityDescriptorManager.XTEntityDescriptorType.DICT:
            for category_key in category_content:
                return_dict[category_key] = None
        return return_dict

    @staticmethod
    def get_compound_key(
        entity: EntityDescription,
        key_fields: list[str | tuple[str, ...]],
    ) -> str | None:
        compound_key: str | None = None
        for key in key_fields:
            if isinstance(key, tuple):
                for sub_key in key:
                    if hasattr(entity, sub_key):
                        key_part = getattr(entity, sub_key)
                        if key_part is not None:
                            if compound_key is None:
                                compound_key = str(key_part)
                            else:
                                compound_key = f"{compound_key}|{key_part}"
                            break
            else:
                if hasattr(entity, key):
                    key_part = getattr(entity, key)
                    if key_part is not None:
                        if compound_key is None:
                            compound_key = str(key_part)
                        else:
                            compound_key = f"{compound_key}|{key_part}"
        return compound_key

    @staticmethod
    def get_empty_descriptor(reference_descriptor: Any) -> Any:
        ref_type = XTEntityDescriptorManager._get_param_type(reference_descriptor)
        match ref_type:
            case XTEntityDescriptorManager.XTEntityDescriptorType.DICT:
                return {}
            case XTEntityDescriptorManager.XTEntityDescriptorType.LIST:
                return []
            case XTEntityDescriptorManager.XTEntityDescriptorType.TUPLE:
                return tuple()
            case XTEntityDescriptorManager.XTEntityDescriptorType.STRING:
                return ""
            case XTEntityDescriptorManager.XTEntityDescriptorType.SET:
                return set()
            case _:
                return None

    @staticmethod
    def merge_descriptors(
        base_descriptors: Any,
        descriptors_to_add: Any,
        key_fields: list[str | tuple[str, ...]],
        entity_type: type[Any] | None,
    ) -> Any:
        descr1_type = XTEntityDescriptorManager._get_param_type(base_descriptors)
        descr2_type = XTEntityDescriptorManager._get_param_type(descriptors_to_add)
        if (
            descr1_type != descr2_type
            or descr1_type == XTEntityDescriptorManager.XTEntityDescriptorType.UNKNOWN
        ):
            LOGGER.warning(
                f"Merging of descriptors failed, non-matching include/exclude {descr1_type} VS {descr2_type}",
                stack_info=True,
            )
            return base_descriptors
        match descr1_type:
            case XTEntityDescriptorManager.XTEntityDescriptorType.DICT:
                return_dict: dict[str, Any] = {}
                base_cross = None
                add_cross = None
                cross_both = None
                if CROSS_CATEGORY_DEVICE_DESCRIPTOR in base_descriptors:
                    base_cross = base_descriptors[CROSS_CATEGORY_DEVICE_DESCRIPTOR]
                if CROSS_CATEGORY_DEVICE_DESCRIPTOR in descriptors_to_add:
                    add_cross = descriptors_to_add[CROSS_CATEGORY_DEVICE_DESCRIPTOR]
                if base_cross is not None and add_cross is not None:
                    cross_both = XTEntityDescriptorManager.merge_descriptors(
                        base_cross, add_cross, key_fields, entity_type
                    )
                elif base_cross is not None:
                    cross_both = base_cross
                elif add_cross is not None:
                    cross_both = add_cross
                for key in base_descriptors:
                    merged_descriptors = base_descriptors[key]
                    if cross_both is not None:
                        merged_descriptors = (
                            XTEntityDescriptorManager.merge_descriptors(
                                merged_descriptors,
                                cross_both,
                                key_fields,
                                entity_type,
                            )
                        )
                    if key in descriptors_to_add:
                        merged_descriptors = (
                            XTEntityDescriptorManager.merge_descriptors(
                                merged_descriptors,
                                descriptors_to_add[key],
                                key_fields,
                                entity_type,
                            )
                        )
                    return_dict[key] = merged_descriptors
                for key in descriptors_to_add:
                    if key not in base_descriptors:
                        merged_descriptors = descriptors_to_add[key]
                        if cross_both is not None:
                            merged_descriptors = (
                                XTEntityDescriptorManager.merge_descriptors(
                                    cross_both,
                                    merged_descriptors,
                                    key_fields,
                                    entity_type,
                                )
                            )
                        return_dict[key] = merged_descriptors
                return return_dict
            case XTEntityDescriptorManager.XTEntityDescriptorType.LIST:
                return_list: list = []
                var_type = XTEntityDescriptorManager.XTEntityDescriptorType.UNKNOWN
                added_compound_keys: list[str] = []
                if descriptors_to_add:
                    var_type = XTEntityDescriptorManager._get_param_type(
                        descriptors_to_add[0]
                    )
                elif base_descriptors:
                    var_type = XTEntityDescriptorManager._get_param_type(
                        base_descriptors[0]
                    )
                base_descr_keys: dict[str, EntityDescription | None] = (
                    XTEntityDescriptorManager.get_category_dict(
                        base_descriptors, key_fields
                    )
                )
                for descriptor in descriptors_to_add:
                    match var_type:
                        case XTEntityDescriptorManager.XTEntityDescriptorType.ENTITY:
                            entity_to_add = cast(EntityDescription, descriptor)
                            compound_key = XTEntityDescriptorManager.get_compound_key(
                                entity_to_add, key_fields
                            )
                            if compound_key is None:
                                continue
                            if compound_key not in base_descr_keys:
                                return_list.append(entity_to_add)
                                added_compound_keys.append(compound_key)
                            else:
                                if base_entity := base_descr_keys[compound_key]:
                                    added_compound_keys.append(compound_key)
                                    return_list.append(
                                        XTEntityDescriptorManager.merge_descriptor(
                                            base_entity, entity_to_add, entity_type
                                        )
                                    )

                        case XTEntityDescriptorManager.XTEntityDescriptorType.STRING:
                            if descriptor not in base_descr_keys:
                                return_list.append(descriptor)
                for compound_key, base_descriptor in base_descr_keys.items():
                    match var_type:
                        case XTEntityDescriptorManager.XTEntityDescriptorType.ENTITY:
                            if compound_key not in added_compound_keys:
                                return_list.append(base_descriptor)
                        case XTEntityDescriptorManager.XTEntityDescriptorType.STRING:
                            return_list.append(compound_key)
                return return_list
            case XTEntityDescriptorManager.XTEntityDescriptorType.TUPLE:
                return tuple(
                    XTEntityDescriptorManager.merge_descriptors(
                        list(base_descriptors),
                        list(descriptors_to_add),
                        key_fields,
                        entity_type,
                    )
                )
            case XTEntityDescriptorManager.XTEntityDescriptorType.SET:
                return set(
                    XTEntityDescriptorManager.merge_descriptors(
                        list(base_descriptors),
                        list(descriptors_to_add),
                        key_fields,
                        entity_type,
                    )
                )
            case XTEntityDescriptorManager.XTEntityDescriptorType.ENTITY:
                return base_descriptors

    @staticmethod
    def merge_descriptor(
        base: EntityDescription, other: EntityDescription, real_type: type[Any] | None
    ) -> EntityDescription:
        if real_type is None:
            return base
        base_dict: dict[str, Any] = base.__dict__  # type: ignore
        if (
            other.translation_placeholders is not None
            and base.translation_placeholders is None
        ):
            base_dict["translation_key"] = other.translation_key
            base_dict["translation_placeholders"] = other.translation_placeholders
        return real_type(**base_dict)

    @staticmethod
    def exclude_descriptors(base_descriptors: Any, exclude_descriptors: Any) -> Any:
        base_type = XTEntityDescriptorManager._get_param_type(base_descriptors)
        exclude_type = XTEntityDescriptorManager._get_param_type(exclude_descriptors)
        if (
            base_type != exclude_type
            or base_type == XTEntityDescriptorManager.XTEntityDescriptorType.UNKNOWN
        ):
            LOGGER.warning(
                f"Merging of descriptors failed, non-matching include/exclude {base_type} VS {exclude_type}",
                stack_info=True,
            )
            return base_descriptors
        match base_type:
            case XTEntityDescriptorManager.XTEntityDescriptorType.DICT:
                return_dict: dict[str, Any] = {}
                for key in base_descriptors:
                    if key in exclude_descriptors:
                        exclude_result = XTEntityDescriptorManager.exclude_descriptors(
                            base_descriptors[key], exclude_descriptors[key]
                        )
                        if exclude_result:
                            return_dict[key] = exclude_result
                    else:
                        return_dict[key] = base_descriptors[key]
                return return_dict
            case XTEntityDescriptorManager.XTEntityDescriptorType.LIST:
                return_list: list = []
                exclude_keys: list[str] = []
                var_type = XTEntityDescriptorManager.XTEntityDescriptorType.UNKNOWN
                if base_descriptors:
                    var_type = XTEntityDescriptorManager._get_param_type(
                        base_descriptors[0]
                    )
                for descriptor in exclude_descriptors:
                    match var_type:
                        case XTEntityDescriptorManager.XTEntityDescriptorType.ENTITY:
                            entity = cast(EntityDescription, descriptor)
                            exclude_keys.append(entity.key)
                        case XTEntityDescriptorManager.XTEntityDescriptorType.STRING:
                            exclude_keys.append(descriptor)
                for descriptor in base_descriptors:
                    match var_type:
                        case XTEntityDescriptorManager.XTEntityDescriptorType.ENTITY:
                            entity = cast(EntityDescription, descriptor)
                            if entity.key not in exclude_keys:
                                return_list.append(descriptor)
                        case XTEntityDescriptorManager.XTEntityDescriptorType.STRING:
                            if descriptor not in exclude_keys:
                                return_list.append(descriptor)
                return return_list
            case XTEntityDescriptorManager.XTEntityDescriptorType.TUPLE:
                return tuple(
                    XTEntityDescriptorManager.exclude_descriptors(
                        list(base_descriptors), list(exclude_descriptors)
                    )
                )
            case XTEntityDescriptorManager.XTEntityDescriptorType.SET:
                return set(
                    XTEntityDescriptorManager.exclude_descriptors(
                        list(base_descriptors), list(exclude_descriptors)
                    )
                )

    @staticmethod
    def _get_param_type(param) -> XTEntityDescriptorManager.XTEntityDescriptorType:
        if param is None:
            LOGGER.warning(
                "_get_param_type is returning UNKNOWN because of None input",
                stack_info=True,
            )
            return XTEntityDescriptorManager.XTEntityDescriptorType.UNKNOWN
        elif isinstance(param, dict):
            return XTEntityDescriptorManager.XTEntityDescriptorType.DICT
        elif isinstance(param, list):
            return XTEntityDescriptorManager.XTEntityDescriptorType.LIST
        elif isinstance(param, tuple):
            return XTEntityDescriptorManager.XTEntityDescriptorType.TUPLE
        elif isinstance(param, set):
            return XTEntityDescriptorManager.XTEntityDescriptorType.SET
        elif isinstance(param, str):
            return XTEntityDescriptorManager.XTEntityDescriptorType.STRING
        elif isinstance(param, XTEntityDescriptorManager.entity_type):
            return XTEntityDescriptorManager.XTEntityDescriptorType.ENTITY
        else:
            LOGGER.warning(
                f"Type {type(param)} is not handled in _get_param_type (bases: {type(param).__mro__}) check: {XTEntityDescriptorManager.entity_type}"
            )
            return XTEntityDescriptorManager.XTEntityDescriptorType.UNKNOWN


class XTEntity(TuyaEntity):
    class XTEntitySharedAttributes(StrEnum):
        IGNORE_OTHER_DP_CODE_HANDLER = "ignore_other_dp_code_handler"

    def __init__(
        self,
        device: mm.XTDevice,
        device_manager: mm.MultiManager,
        *args,
        **kwargs,
    ) -> None:
        self.device = device
        self.device_manager = device_manager
        self.description = kwargs.get("description", None)
        try:
            super(XTEntity, self).__init__(
                device,
                device_manager,
                *args,
                **kwargs,
            )
        except Exception as e:
            # In case we have an error, do nothing
            LOGGER.exception(e)
            LOGGER.warning(f"Error calling super constructor: {e}", stack_info=True)
            pass

    def get_type_information(
        self, wrapper: TuyaDeviceWrapper
    ) -> TuyaTypeInformation | None:
        if hasattr(wrapper, "type_information"):
            type_information = getattr(wrapper, "type_information")
            if type_information is not None:
                return type_information
        return None

    def get_dptype_from_dpcode_wrapper(
        self, wrapper: TuyaDeviceWrapper
    ) -> TuyaDPType | None:
        # Probably not working. Just kept for backward compatibility
        if type_information := self.get_type_information(wrapper=wrapper):
            if hasattr(type_information, "_DPTYPE"):
                return type_information._DPTYPE

        # This is the one that should work
        if hasattr(wrapper, "_DPTYPE"):
            return getattr(wrapper, "_DPTYPE")
        return None

    @staticmethod
    def mark_overriden_entities_as_disabled(hass: HomeAssistant, device: sc.XTDevice):
        device_registry = dr.async_get(hass)
        entity_registry = er.async_get(hass)
        hass_devices = device_registry.async_get_devices(
            identifiers={(DOMAIN, device.id), (DOMAIN_ORIG, device.id)}
        )
        entity_platforms = async_get_platforms(hass, DOMAIN_ORIG)
        for hass_device in hass_devices:
            hass_entities = er.async_entries_for_device(
                entity_registry,
                device_id=hass_device.id,
                include_disabled_entities=False,
            )
            for entity_registration in hass_entities:
                for entity_platform in entity_platforms:
                    if entity_registration.entity_id in entity_platform.entities:
                        entity_instance_platform = Platform(entity_platform.domain)
                        if entity_instance_platform in FULLY_OVERRIDEN_PLATFORMS:
                            entity_registry.async_update_entity(
                                entity_id=entity_registration.entity_id,
                                disabled_by=RegistryEntryDisabler.USER,
                            )

    @staticmethod
    def register_current_entities_as_handled_dpcode(
        hass: HomeAssistant, device: sc.XTDevice
    ):
        device_registry = dr.async_get(hass)
        entity_registry = er.async_get(hass)
        hass_devices = device_registry.async_get_devices(
            identifiers={(DOMAIN, device.id), (DOMAIN_ORIG, device.id)}
        )
        entity_platforms = async_get_platforms(hass, DOMAIN_ORIG)
        for hass_device in hass_devices:
            # Pre-compute unique_ids already claimed by xtend_tuya for this device.
            # When xtend_tuya has a registry entry sharing a unique_id with an
            # official-tuya entity, do NOT mark that dpcode as handled — xtend_tuya
            # must create its own live entity to back the existing registry entry.
            xt_unique_ids = {
                e.unique_id
                for e in er.async_entries_for_device(
                    entity_registry,
                    device_id=hass_device.id,
                    include_disabled_entities=True,
                )
                if e.platform == DOMAIN
            }
            hass_entities = er.async_entries_for_device(
                entity_registry,
                device_id=hass_device.id,
                include_disabled_entities=False,
            )
            for entity_registration in hass_entities:
                for entity_platform in entity_platforms:
                    if entity_registration.entity_id in entity_platform.entities:
                        entity_instance = entity_platform.entities[
                            entity_registration.entity_id
                        ]
                        entity_instance_platform = Platform(entity_platform.domain)
                        entity_description: EntityDescription | None = None
                        if hasattr(entity_instance, "entity_description"):
                            entity_description = entity_instance.entity_description
                        if entity_description is not None:
                            dpcode = XTEntity._get_description_dpcode(
                                entity_description
                            )
                            orig_uid = getattr(entity_instance, "_attr_unique_id", None)
                            if orig_uid is None or orig_uid not in xt_unique_ids:
                                XTEntity.register_handled_dpcode(
                                    device, entity_instance_platform, dpcode
                                )

    @staticmethod
    def register_handled_dpcode(device: sc.XTDevice, platform: Platform, dpcode: str):
        handled_dpcodes: dict[str, list[str]] = cast(
            dict[str, list[str]],
            device.get_preference(sc.XTDevice.XTDevicePreference.HANDLED_DPCODES, {}),
        )
        if platform not in handled_dpcodes:
            handled_dpcodes[platform] = []
        if dpcode not in handled_dpcodes[platform]:
            handled_dpcodes[platform].append(dpcode)
        device.set_preference(
            sc.XTDevice.XTDevicePreference.HANDLED_DPCODES, handled_dpcodes
        )

    @staticmethod
    def is_dpcode_handled(device: sc.XTDevice, platform: Platform, dpcode: str) -> bool:
        handled_dpcodes: dict[str, list[str]] = cast(
            dict[str, list[str]],
            device.get_preference(sc.XTDevice.XTDevicePreference.HANDLED_DPCODES, {}),
        )
        if platform not in handled_dpcodes:
            return False
        if dpcode in handled_dpcodes[platform]:
            return True
        return False

    @staticmethod
    def supports_description(
        device: sc.XTDevice,
        platform: Platform,
        description: EntityDescription,
        first_pass: bool,
        externally_managed_dpcodes: list[str] = [],
        key_fields: list[str | tuple[str, ...]] | None = None,
        multi_manager: mm.MultiManager | None = None,
    ) -> bool:
        result, dpcode = XTEntity._supports_description(
            device,
            platform,
            description,
            first_pass,
            externally_managed_dpcodes,
            key_fields,
        )
        if result is True:
            # Register the code as being handled by the device
            XTEntity.register_handled_dpcode(device, platform, dpcode)
            if key_fields is not None:
                compound_key = XTEntityDescriptorManager.get_compound_key(
                    description, key_fields
                )
                if compound_key is not None:
                    XTEntity.register_handled_dpcode(device, platform, compound_key)
        return result

    @staticmethod
    def _get_description_dpcode(description: EntityDescription) -> str:
        dpcode = description.key
        if hasattr(description, "dpcode"):
            new_dpcode = getattr(description, "dpcode")
            if new_dpcode is not None:
                dpcode = new_dpcode

        return dpcode

    @staticmethod
    def _supports_description(
        device: sc.XTDevice,
        platform: Platform,
        description: EntityDescription,
        first_pass: bool,
        externally_managed_dpcodes: list[str],
        key_fields: list[str | tuple[str, ...]] | None = None,
    ) -> tuple[bool, str]:
        dpcode = XTEntity._get_description_dpcode(description)
        compound_key = None
        ignore_other_dp_code_handler: bool = getattr(
            description,
            XTEntity.XTEntitySharedAttributes.IGNORE_OTHER_DP_CODE_HANDLER,
            False,
        )
        if key_fields is not None:
            compound_key = XTEntityDescriptorManager.get_compound_key(
                description, key_fields
            )
        if (
            XTEntity.is_dpcode_handled(device, platform, dpcode) is True
            and ignore_other_dp_code_handler is False
        ):
            if (
                compound_key is None
                or XTEntity.is_dpcode_handled(device, platform, compound_key) is True
            ):
                return False, dpcode
        if first_pass is True:
            if dpcode in device.status:
                return True, dpcode
            return False, dpcode
        else:
            # if device.force_compatibility is True:
            #    return False, dpcode

            all_aliases = device.get_all_status_code_aliases()
            if current_status := all_aliases.get(dpcode):
                if (
                    XTEntity.is_dpcode_handled(device, platform, current_status)
                    is False
                ):
                    # Remapping DPCode is not allowed in the new DPCode wrapper paradigm, this might cause issues
                    # but for now I don't see a better way to handle this
                    # device.replace_status_code_with_another(current_status, dpcode, False)
                    return True, dpcode
        return False, dpcode

    @staticmethod
    def __is_dpcode_suitable_for_platform(
        device: sc.XTDevice, dpcode: str, platform: Platform
    ) -> bool:
        dpcode_info = device.get_dpcode_information(dpcode=dpcode)
        if (
            dpcode_info is None
            or dpcode_info.dptype is None
            or dpcode_info.dpid
            is None  # DPcodes added as virtual dpcodes have a DPID = 0
        ):
            return False
        match platform:
            case Platform.BINARY_SENSOR:
                if dpcode_info.dptype not in [TuyaDPType.BOOLEAN, TuyaDPType.BITMAP]:
                    return False
                if dpcode_info.read_only is True:
                    return True
            case Platform.SENSOR:
                if dpcode_info.dptype not in [
                    TuyaDPType.ENUM,
                    TuyaDPType.INTEGER,
                    TuyaDPType.STRING,
                    TuyaDPType.JSON,
                ]:
                    return False
                if dpcode_info.read_only is True:
                    return True
            case Platform.NUMBER:
                if dpcode_info.dptype not in [TuyaDPType.INTEGER]:
                    return False
                if (
                    dpcode_info.read_write is True
                    and dpcode_info.min is not None
                    and dpcode_info.max is not None
                    and dpcode_info.scale is not None
                    and dpcode_info.step is not None
                ):
                    return True
            case Platform.SELECT:
                if dpcode_info.dptype not in [TuyaDPType.ENUM]:
                    return False
                if dpcode_info.read_write is True:
                    return True
            case Platform.LIGHT:
                if dpcode_info.dptype not in [TuyaDPType.JSON, TuyaDPType.RAW]:
                    return False
                if (
                    dpcode_info.read_write is True
                    and dpcode_info.value_descr_dict.get("h") is not None
                    and dpcode_info.value_descr_dict.get("s") is not None
                    and dpcode_info.value_descr_dict.get("v") is not None
                ):
                    return True
            case Platform.SWITCH:
                if dpcode_info.dptype not in [TuyaDPType.BOOLEAN]:
                    return False
                if dpcode_info.read_write is True:
                    return True
        return False

    @staticmethod
    def get_generic_dpcodes_for_this_platform(
        device: sc.XTDevice, platform: Platform
    ) -> list[str]:
        return_list: list[str] = []
        for dpcode in device.status:
            # Don't add already handled DPCodes
            if XTEntity.is_dpcode_handled(device, platform, dpcode) is True:
                continue

            # Filter DPCodes that are not for the current platform
            if (
                XTEntity.__is_dpcode_suitable_for_platform(device, dpcode, platform)
                is False
            ):
                continue
            return_list.append(dpcode)
        return return_list

    @staticmethod
    def filter_generic_dpcodes(
        device: sc.XTDevice,
        platform: Platform,
        exclude_descriptors: dict[str, Any] | tuple[dict[str, Any], ...] | None,
    ) -> list[str]:
        """Generic dp codes for the platform, minus the codes explicitly
        described in the given descriptor dict(s) for the device's category.

        Used to not offer a generic (state-holding) entity for a dp that is
        already exposed as a binary sensor or a stateless event for the
        category (a latching status flag such as the videolock "hijack"
        alarm is not controllable).
        """
        dp_codes = XTEntity.get_generic_dpcodes_for_this_platform(device, platform)
        if not exclude_descriptors:
            return dp_codes
        if isinstance(exclude_descriptors, dict):
            exclude_descriptors = (exclude_descriptors,)
        excluded: set[str] = set()
        for descriptors in exclude_descriptors:
            excluded.update(
                XTEntityDescriptorManager.get_category_keys(
                    XTEntityDescriptorManager.get_category_descriptors(
                        descriptors, device.category
                    )
                )
            )
        if not excluded:
            return dp_codes
        return [dpcode for dpcode in dp_codes if dpcode not in excluded]

    @staticmethod
    def get_human_name(technical_name: str) -> str:
        human_name = technical_name
        human_name = human_name.replace("_", " ")
        human_name = human_name.capitalize()
        return human_name

    @staticmethod
    def get_device_classes_from_uom(
        device_class_dict: dict[Any, set[type[StrEnum] | str | None]],
    ) -> dict[type[StrEnum] | str, str | set[str]]:
        return_dict: dict[type[StrEnum] | str, str | set[str]] = {}
        for device_class, uom_set in device_class_dict.items():
            for uom in uom_set:
                if uom is None:
                    continue
                if isinstance(uom, str):
                    if uom not in return_dict:
                        return_dict[uom] = device_class.value
                    else:
                        if isinstance(return_dict[uom], str):
                            return_dict[uom] = {
                                str(return_dict[uom]),
                                device_class.value,
                            }
                        elif isinstance(return_dict[uom], set):
                            return_dict[uom].add(device_class.value)  # type: ignore
                elif issubclass(uom, StrEnum):
                    for uom_value in uom:
                        if uom_value not in return_dict:
                            return_dict[uom_value] = device_class.value
                        else:
                            if isinstance(return_dict[uom_value], str):
                                return_dict[uom_value] = {
                                    str(return_dict[uom_value]),
                                    device_class.value,
                                }
                            elif isinstance(return_dict[uom_value], set):
                                return_dict[uom_value].add(device_class.value)  # type: ignore
        return return_dict

    def get_configurable_properties_type(self) -> type[Any] | None:
        return None

    def get_configurable_properties_key(self) -> str | None:
        return None

    def get_configurable_properties_dpcode(self) -> str:
        return self.description.key if self.description is not None else ""

    def get_configurable_properties(self) -> Any | None:
        property_type = self.get_configurable_properties_type()
        property_key = self.get_configurable_properties_key()
        if property_type is None or property_key is None:
            return None
        stored_configuration = self.device_manager.get_device_stored_property(
            device_id=self.device.id,
            dpcode=self.get_configurable_properties_dpcode(),
            prop_name=property_key,
        )
        new_config = property_type()
        if stored_configuration is not None and isinstance(stored_configuration, dict):
            for key in stored_configuration:
                if hasattr(new_config, key):
                    setattr(new_config, key, stored_configuration[key])
            return new_config
        return new_config

    def set_configurable_properties(self, configurable_properties: Any):
        property_type = self.get_configurable_properties_type()
        property_key = self.get_configurable_properties_key()
        if property_type is None or property_key is None:
            return None

        if isinstance(configurable_properties, property_type):
            self.device_manager.set_device_stored_property(
                device_id=self.device.id,
                dpcode=self.get_configurable_properties_dpcode(),
                prop_name=property_key,
                prop_value=configurable_properties.__dict__,
            )
            self.refresh_configurable_properties()
        else:
            LOGGER.warning(
                f"set_configurable_properties tried to save incompatible type: {type(configurable_properties)}"
            )

    def refresh_configurable_properties(self):
        return None

    @staticmethod
    def get_device_class_from_uom(
        dpcode_information: sc.XTDevice.XTDeviceDPCodeInformation | None,
        device_class_from_uom_dict: dict[type[StrEnum] | str, str | set[str]],
        device: sc.XTDevice,
    ) -> Any | None:
        if dpcode_information is None:
            return None
        if dpcode_information.unit in device_class_from_uom_dict:
            if isinstance(device_class_from_uom_dict[dpcode_information.unit], str):
                return device_class_from_uom_dict[dpcode_information.unit]
            elif isinstance(device_class_from_uom_dict[dpcode_information.unit], set):
                return XTEntity.determine_most_probable_device_class_from_uom(
                    dpcode_information,
                    device_class_from_uom_dict[dpcode_information.unit],  # type: ignore
                    device,
                )
        if dpcode_information.unit is not None:
            LOGGER.warning(
                f"Unit {dpcode_information.unit} not known, device is {device.name} ({dpcode_information.dpcode}), please report to developer."
            )
        return None

    @staticmethod
    def determine_most_probable_device_class_from_uom(
        dpcode_information: sc.XTDevice.XTDeviceDPCodeInformation,
        proposed_device_class: set[str],
        device: sc.XTDevice,
    ) -> Any | None:
        if dpcode_information.dpcode in DPCODE_PREFERED_DEVICE_CLASS:
            if (
                DPCODE_PREFERED_DEVICE_CLASS[dpcode_information.dpcode] is None
                or DPCODE_PREFERED_DEVICE_CLASS[dpcode_information.dpcode]
                in proposed_device_class
            ):
                return DPCODE_PREFERED_DEVICE_CLASS[dpcode_information.dpcode]
        LOGGER.warning(
            f"Multiple possible device class {proposed_device_class} for unit {dpcode_information.unit} on device {device.name} ({dpcode_information.dpcode}), unable to determine the most probable one, returning None. Please report to developer.",
        )
        return None
