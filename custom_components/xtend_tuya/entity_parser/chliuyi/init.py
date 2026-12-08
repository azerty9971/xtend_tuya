"""Entity parser plugin for CHLIUYI three-phase breakers."""

from __future__ import annotations

from typing import Any

from homeassistant.const import Platform

from ..entity_parser import XTCustomEntityParser
from .switch import CHLIUYI_SWITCHES


def get_plugin_instance() -> XTCustomEntityParser | None:
    """Return the CHLIUYI entity parser."""
    return ChliuyiEntityParser()


class ChliuyiEntityParser(XTCustomEntityParser):
    """Provide CHLIUYI-specific entity descriptions."""

    def get_descriptors_to_merge(self, platform: Platform) -> Any:
        """Return the descriptors for the requested platform."""
        if platform is Platform.SWITCH:
            return CHLIUYI_SWITCHES
        return None
