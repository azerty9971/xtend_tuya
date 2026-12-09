"""Self-check for light_scene_codec.py (dreamlight_scene_mode DP).

Standalone (no HA import). DEVICE_SCENE is a real value reported by a
"24KEY SPI GRB" pixel strip controller (category "dd", product id
lcgkyadszsrr9jzj); FOREST_DAY is a scene of Tuya's reference panel that
the same device accepted and reported back. Run:
`python tests/test_light_scene_codec.py` or with pytest.
"""

import importlib.util
import pathlib
import sys

_PATH = (
    pathlib.Path(__file__).resolve().parent.parent
    / "custom_components"
    / "xtend_tuya"
    / "light_scene_codec.py"
)
_spec = importlib.util.spec_from_file_location("light_scene_codec", _PATH)
codec = importlib.util.module_from_spec(_spec)
# dataclasses resolves the annotations through sys.modules
sys.modules[_spec.name] = codec
_spec.loader.exec_module(codec)

DEVICE_SCENE = "AU8PGRkAAABkALxkAC1OAABkAGQ8"
DEVICE_SCENE_EDITED = "AU8PMjIAAABkALxkAC1OAABkAGQ8"
FOREST_DAY = "ASYCWVlgAABkAJxjALxiAHtg"


def test_decode_real_payload():
    scene = codec.decode(DEVICE_SCENE)
    assert scene is not None
    assert scene.version == 1
    assert scene.scene_id == 79
    assert scene.mode == 15
    assert (scene.interval, scene.change_time) == (25, 25)
    assert (scene.option_a, scene.option_b, scene.option_c) == (0, 0, 0)
    assert scene.brightness == 100
    assert scene.colours == [(188, 100), (45, 78), (0, 100), (100, 60)]


def test_encode_round_trip():
    for raw in (DEVICE_SCENE, FOREST_DAY, *[v for _, v in codec.BUILTIN_SCENES.values()]):
        assert codec.encode(codec.decode(raw)) == raw


def test_decode_rejects_bad_values():
    assert codec.decode(None) is None
    assert codec.decode("") is None
    assert codec.decode(12) is None
    assert codec.decode("not base64!") is None
    # Too short, and a colour cut in the middle
    assert codec.decode("AU8PGRk=") is None
    assert codec.decode("AU8PGRkAAABkALw=") is None
    assert codec.scene_id("AU8PGRk=") is None


def test_builtin_scenes_are_valid():
    for builtin_id, (key, raw) in codec.BUILTIN_SCENES.items():
        scene = codec.decode(raw)
        assert scene is not None, key
        assert scene.scene_id == builtin_id, key
        assert scene.colours, key
    assert codec.BUILTIN_SCENES[38] == ("forest_day", FOREST_DAY)


def test_library_builtin_only():
    library = codec.SceneLibrary()
    assert library.options() == [
        "thanksgiving",
        "sea_dream",
        "cool_summer",
        "forest_day",
        "summer_idyll",
        "football_day",
    ]
    assert library.option_for(FOREST_DAY) == "forest_day"
    assert library.payload_for("forest_day") == FOREST_DAY
    assert library.option_for(DEVICE_SCENE) is None
    assert library.payload_for("Scene 79") is None
    assert library.to_storage() == {}
    # A built-in scene reported as is does not need to be stored
    assert library.learn(FOREST_DAY) is False
    assert library.to_storage() == {}


def test_library_learns_reported_scene():
    library = codec.SceneLibrary()
    assert library.learn(DEVICE_SCENE) is True
    assert library.learn(DEVICE_SCENE) is False
    assert library.options()[-1] == "Scene 79"
    assert library.option_for(DEVICE_SCENE) == "Scene 79"
    assert library.payload_for("Scene 79") == DEVICE_SCENE
    assert library.to_storage() == {"79": {"data": DEVICE_SCENE}}
    assert library.learn("garbage") is False

    # The same scene adjusted in the app: the last reported value wins
    assert library.learn(DEVICE_SCENE_EDITED) is True
    assert library.options().count("Scene 79") == 1
    assert library.payload_for("Scene 79") == DEVICE_SCENE_EDITED


def test_library_rename_and_storage_round_trip():
    library = codec.SceneLibrary()
    library.learn(DEVICE_SCENE)
    assert library.name_for(DEVICE_SCENE) == ""
    assert library.rename(DEVICE_SCENE, "  Northern lights ") is True
    assert library.rename(DEVICE_SCENE, "Northern lights") is False
    assert library.name_for(DEVICE_SCENE) == "Northern lights"
    assert library.option_for(DEVICE_SCENE) == "Northern lights"
    assert library.payload_for("Northern lights") == DEVICE_SCENE

    restored = codec.SceneLibrary(library.to_storage())
    assert restored.options() == library.options()
    assert restored.payload_for("Northern lights") == DEVICE_SCENE

    # Removing the name brings the default label back
    assert restored.rename(DEVICE_SCENE, "") is True
    assert restored.option_for(DEVICE_SCENE) == "Scene 79"
    assert restored.to_storage() == {"79": {"data": DEVICE_SCENE}}


def test_library_rename_builtin_and_duplicates():
    library = codec.SceneLibrary()
    library.learn(DEVICE_SCENE)
    # A built-in scene can be renamed without storing its value
    assert library.rename(FOREST_DAY, "Forest") is True
    assert library.to_storage()["38"] == {"name": "Forest"}
    assert library.payload_for("Forest") == FOREST_DAY
    assert "forest_day" not in library.options()
    assert library.rename(FOREST_DAY, "") is True
    assert "38" not in library.to_storage()

    # Two scenes with the same name stay selectable
    library.rename(DEVICE_SCENE, "forest_day")
    assert library.options().count("forest_day") == 1
    assert library.option_for(DEVICE_SCENE) == "forest_day (79)"
    assert library.payload_for("forest_day (79)") == DEVICE_SCENE
    assert library.payload_for("forest_day") == FOREST_DAY


def test_library_ignores_broken_storage():
    library = codec.SceneLibrary(
        {"abc": {"data": "x"}, "80": "nope", "81": {"data": 5}, "79": {"data": DEVICE_SCENE}}
    )
    assert library.to_storage() == {"79": {"data": DEVICE_SCENE}}
    assert codec.SceneLibrary("nope").options() == codec.SceneLibrary().options()


if __name__ == "__main__":
    for _name, _func in list(globals().items()):
        if _name.startswith("test_") and callable(_func):
            _func()
            print(f"ok {_name}")
