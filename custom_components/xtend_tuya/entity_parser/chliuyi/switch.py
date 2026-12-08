from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tuya_device_handlers.definition.switch import SwitchDefinition

from ...ha_tuya_integration.tuya_integration_imports import (
    TuyaCustomerDevice,
    TuyaDPCodeBooleanWrapper,
)
from ...multi_manager.multi_manager import MultiManager, XTDevice
from ...switch import XTSwitchEntity, XTSwitchEntityDescription
from .const import (
    CHLIUYI_CATEGORY,
    CHLIUYI_DP_SWITCH,
    CHLIUYI_DP_SWITCH_OFF,
    CHLIUYI_DP_SWITCH_ON,
    CHLIUYI_DP_SWITCH_STATUS,
    CHLIUYI_GLOBAL_RELAY_MASK,
    CHLIUYI_PRODUCT_ID,
    CHLIUYI_RAW_RELAY_COMMAND,
)


class ChliuyiGlobalRelaySwitchWrapper(TuyaDPCodeBooleanWrapper):

    def read_device_status(self, device: TuyaCustomerDevice) -> bool | None:
        status = device.status.get(CHLIUYI_DP_SWITCH_STATUS)
        if status is None:
            return None
        try:
            return bool(int(status) & CHLIUYI_GLOBAL_RELAY_MASK)
        except (TypeError, ValueError):
            return None

    def skip_update(
        self,
        device: TuyaCustomerDevice,
        updated_status_properties: list[str] | None,
        dp_timestamps: dict[str, int] | None = None,
    ) -> bool:
        if updated_status_properties is None:
            return False
        return CHLIUYI_DP_SWITCH_STATUS not in updated_status_properties

    def get_update_commands(
        self, device: TuyaCustomerDevice, value: bool
    ) -> list[dict[str, Any]]:
        return [
            {
                "code": (CHLIUYI_DP_SWITCH_ON if value else CHLIUYI_DP_SWITCH_OFF),
                "value": CHLIUYI_RAW_RELAY_COMMAND,
            }
        ]


@dataclass(frozen=True)
class ChliuyiSwitchEntityDescription(XTSwitchEntityDescription):

    def get_entity_instance(
        self,
        device: XTDevice,
        device_manager: MultiManager,
        description: XTSwitchEntityDescription,
        definition: SwitchDefinition,
    ) -> XTSwitchEntity:
        if getattr(device, "product_id", None) == CHLIUYI_PRODUCT_ID and (
            wrapper := ChliuyiGlobalRelaySwitchWrapper.find_dpcode(
                device, description.key, prefer_function=True
            )
        ):
            definition = SwitchDefinition(switch_wrapper=wrapper)

        return XTSwitchEntity(
            device=device,
            device_manager=device_manager,
            description=description,
            definition=definition,
        )


CHLIUYI_SWITCHES: dict[str, tuple[XTSwitchEntityDescription, ...]] = {
    CHLIUYI_CATEGORY: (
        ChliuyiSwitchEntityDescription(
            key=CHLIUYI_DP_SWITCH,
            translation_key="switch_1",
        ),
    ),
}
