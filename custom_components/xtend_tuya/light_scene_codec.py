"""Codec and scene list for the Tuya `dreamlight_scene_mode` DP.

Used by addressable (pixel) light strips and strings. The DP carries one
whole scene, base64 encoded:

    byte 0      : protocol version (1)
    byte 1      : scene id (the Smart Life scene library id, 200+ = custom)
    byte 2      : change mode (the effect, 20 = mix of other scenes)
    byte 3      : unit switching interval (0..100)
    byte 4      : unit change time (0..100)
    byte 5      : option A (bit 7 segmented, bit 6 loop, bit 5 transition,
                  bit 4 direction, bits 3-2 effect variant)
    byte 6, 7   : option B, option C (reserved, scene ids in mix mode)
    byte 8      : brightness (0..100, shared by every colour)
    then N x 3  : hue (uint16 big-endian, 0..360), saturation (0..100)

Example (scene 79, 4 colours, 21 bytes):
    AU8PGRkAAABkALxkAC1OAABkAGQ8
    01 | 4f | 0f | 19 19 | 00 00 00 | 64 | 00bc 64 | 002d 4e | 0000 64 | 0064 3c

The scene list of the Smart Life app is not stored on the device and is not
available from the cloud API, so the list offered here is made of:
  - the scenes of Tuya's reference panel for these lights (BUILTIN_SCENES)
  - every scene the device has reported (picked once in the Smart Life app),
    remembered by SceneLibrary and optionally named by the user

This module has no Home Assistant dependency so it can be unit tested alone.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, field
from typing import Any

HEADER_LENGTH = 9
COLOUR_LENGTH = 3
NAME_MAX_LENGTH = 40

STORAGE_DATA = "data"
STORAGE_NAME = "name"

# Categories of the lights that may expose pixel scenes
LIGHT_SCENE_CATEGORIES: tuple[str, ...] = (
    "dc",
    "dd",
    "dj",
    "fwd",
    "gyd",
    "tyndj",
    "xdd",
)

# Storage property holding the scenes reported by a device (see SceneLibrary)
LIGHT_SCENE_STORAGE_KEY = "scenes"


@dataclass
class DreamlightScene:
    """A decoded dreamlight_scene_mode value."""

    scene_id: int
    mode: int
    interval: int = 50
    change_time: int = 50
    option_a: int = 0
    option_b: int = 0
    option_c: int = 0
    brightness: int = 100
    colours: list[tuple[int, int]] = field(default_factory=list)
    version: int = 1


def decode(raw: Any) -> DreamlightScene | None:
    """Decode a base64 DP value, None when it is not a scene."""
    if not raw or not isinstance(raw, str):
        return None
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        return None
    if len(data) < HEADER_LENGTH or (len(data) - HEADER_LENGTH) % COLOUR_LENGTH != 0:
        return None
    colours: list[tuple[int, int]] = []
    for i in range(HEADER_LENGTH, len(data), COLOUR_LENGTH):
        colours.append((int.from_bytes(data[i : i + 2], "big"), data[i + 2]))
    return DreamlightScene(
        version=data[0],
        scene_id=data[1],
        mode=data[2],
        interval=data[3],
        change_time=data[4],
        option_a=data[5],
        option_b=data[6],
        option_c=data[7],
        brightness=data[8],
        colours=colours,
    )


def encode(scene: DreamlightScene) -> str:
    """Encode a scene into the base64 DP value."""
    data = bytearray(
        [
            scene.version,
            scene.scene_id,
            scene.mode,
            scene.interval,
            scene.change_time,
            scene.option_a,
            scene.option_b,
            scene.option_c,
            scene.brightness,
        ]
    )
    for hue, saturation in scene.colours:
        data += hue.to_bytes(2, "big")
        data.append(saturation)
    return base64.b64encode(bytes(data)).decode()


def scene_id(raw: Any) -> int | None:
    """Scene id of a base64 DP value, None when it is not a scene."""
    if (scene := decode(raw)) is None:
        return None
    return scene.scene_id


def _from_hex(hex_value: str) -> str:
    return base64.b64encode(bytes.fromhex(hex_value)).decode()


# Scenes of Tuya's reference strip light panel (tuya-ray-materials,
# template/PublicPanelStripLamp, sceneData.ts): scene id -> (option key, DP value)
# The option key is translated through the "light_scene" select states.
BUILTIN_SCENES: dict[int, tuple[str, str]] = {
    37: ("thanksgiving", _from_hex("01250a484860000064003d64010c5b00ba49001761")),
    43: ("sea_dream", _from_hex("012b035d5d6000006400f73601352b00c634009129")),
    44: (
        "cool_summer",
        _from_hex(
            "012c006464c000006400c85700c85700c85700c857009f2e009f2e009f2e009f2e"
            "00be6400be6400be6400b92c00b92c00b92c00b92c"
        ),
    ),
    38: ("forest_day", _from_hex("012602595960000064009c6300bc62007b60")),
    42: ("summer_idyll", _from_hex("012a0352526000006400885000d23900fb27")),
    41: ("football_day", _from_hex("0129025e5e6000006400006400786400bb64")),
}


class SceneLibrary:
    """The scenes offered for one device: built-in ones plus the reported ones.

    Reported scenes are kept as {"<scene id>": {"data": <DP value>, "name": <str>}}
    (both keys optional), which is the format persisted by the storage manager.
    """

    def __init__(self, stored: Any = None) -> None:
        self._stored: dict[int, dict[str, str]] = {}
        if isinstance(stored, dict):
            for key, entry in stored.items():
                try:
                    stored_id = int(key)
                except (TypeError, ValueError):
                    continue
                if not isinstance(entry, dict):
                    continue
                clean_entry: dict[str, str] = {}
                for entry_key in (STORAGE_DATA, STORAGE_NAME):
                    if isinstance(entry.get(entry_key), str) and entry[entry_key]:
                        clean_entry[entry_key] = entry[entry_key]
                if clean_entry:
                    self._stored[stored_id] = clean_entry

    def to_storage(self) -> dict[str, dict[str, str]]:
        return {str(key): dict(entry) for key, entry in sorted(self._stored.items())}

    def _ids(self) -> list[int]:
        # Built-in scenes first, in the order of the reference panel
        scene_ids = list(BUILTIN_SCENES)
        scene_ids.extend(
            stored_id
            for stored_id, entry in sorted(self._stored.items())
            if stored_id not in BUILTIN_SCENES and STORAGE_DATA in entry
        )
        return scene_ids

    def _base_label(self, target_id: int) -> str:
        if name := self._stored.get(target_id, {}).get(STORAGE_NAME):
            return name
        if target_id in BUILTIN_SCENES:
            return BUILTIN_SCENES[target_id][0]
        return f"Scene {target_id}"

    def _labels(self) -> dict[int, str]:
        labels: dict[int, str] = {}
        used: set[str] = set()
        for current_id in self._ids():
            label = self._base_label(current_id)
            if label in used:
                # Two scenes carry the same name, keep the options distinct
                label = f"{label} ({current_id})"
            used.add(label)
            labels[current_id] = label
        return labels

    def options(self) -> list[str]:
        return list(self._labels().values())

    def option_for(self, raw: Any) -> str | None:
        """Option matching a DP value (matched on the scene id)."""
        if (current_id := scene_id(raw)) is None:
            return None
        return self._labels().get(current_id)

    def id_for(self, option: str) -> int | None:
        for current_id, label in self._labels().items():
            if label == option:
                return current_id
        return None

    def payload_for(self, option: str) -> str | None:
        """DP value to send for an option."""
        if (current_id := self.id_for(option)) is None:
            return None
        if data := self._stored.get(current_id, {}).get(STORAGE_DATA):
            return data
        if current_id in BUILTIN_SCENES:
            return BUILTIN_SCENES[current_id][1]
        return None

    def learn(self, raw: Any) -> bool:
        """Remember a scene reported by the device, True when the library changed.

        The last reported value of a scene id wins, so a scene adjusted in the
        Smart Life app (speed, colours...) is replayed the way it was left.
        """
        if (current_id := scene_id(raw)) is None:
            return False
        entry = self._stored.get(current_id, {})
        known = entry.get(STORAGE_DATA)
        if known is None and current_id in BUILTIN_SCENES:
            known = BUILTIN_SCENES[current_id][1]
        if known == raw:
            return False
        self._stored[current_id] = {**entry, STORAGE_DATA: raw}
        return True

    def name_for(self, raw: Any) -> str | None:
        """User given name of the scene of a DP value, "" when it has none."""
        if (current_id := scene_id(raw)) is None:
            return None
        return self._stored.get(current_id, {}).get(STORAGE_NAME, "")

    def rename(self, raw: Any, name: str) -> bool:
        """Name the scene of a DP value ("" removes the name), True when changed."""
        if (current_id := scene_id(raw)) is None:
            return False
        name = name.strip()[:NAME_MAX_LENGTH]
        entry = dict(self._stored.get(current_id, {}))
        if entry.get(STORAGE_NAME, "") == name:
            return False
        if name:
            entry[STORAGE_NAME] = name
        else:
            entry.pop(STORAGE_NAME, None)
        if entry:
            self._stored[current_id] = entry
        else:
            self._stored.pop(current_id, None)
        return True


def load_scene_library(device_manager: Any, device_id: str, dpcode: str) -> SceneLibrary:
    """Scenes of a device, read from the multi manager's stored properties."""
    return SceneLibrary(
        device_manager.get_device_stored_property(
            device_id=device_id, dpcode=dpcode, prop_name=LIGHT_SCENE_STORAGE_KEY
        )
    )


def store_scene_library(
    device_manager: Any, device_id: str, dpcode: str, library: SceneLibrary
) -> None:
    """Hand the scenes of a device to the multi manager (the caller saves the store)."""
    device_manager.set_device_stored_property(
        device_id=device_id,
        dpcode=dpcode,
        prop_name=LIGHT_SCENE_STORAGE_KEY,
        prop_value=library.to_storage(),
    )
