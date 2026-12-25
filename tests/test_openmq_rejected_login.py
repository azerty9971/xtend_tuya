"""Self-check for XTIOTOpenMQ when the broker answers rc=135 Not authorized.

Standalone (no Home Assistant import): loads openmq.py and xt_tuya_iot_mq.py by
path, with stubs for the HA-bound modules they import. The broker answers and
the access-config API are simulated.

A single rejected login, for instance on the reconnect after a short network
outage, used to stop the queue for good and raise the "failed login" repair
(#1139).

Run: `python tests/test_openmq_rejected_login.py` (needs paho-mqtt, pycryptodome, requests)
"""

import importlib.util
import logging
import pathlib
import sys
import time
import types

from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCode

ROOT = pathlib.Path(__file__).resolve().parent.parent / "custom_components/xtend_tuya"
PKG = "custom_components.xtend_tuya"
MANAGERS = f"{PKG}.multi_manager.managers.tuya_iot"

NOT_AUTHORIZED = ReasonCode(PacketTypes.CONNACK, "Not authorized")
SUCCESS = ReasonCode(PacketTypes.CONNACK, "Success")


def _module(name, **attributes):
    module = types.ModuleType(name)
    module.__path__ = []
    module.__dict__.update(attributes)
    sys.modules[name] = module
    return module


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load_mq():
    parts = f"{MANAGERS}.ipc".split(".") + ["xt_tuya_iot_ipc_manager"]
    for index in range(1, len(parts) + 1):
        _module(".".join(parts[:index]))
    for name in ("homeassistant", "homeassistant.helpers"):
        _module(name)
    _module(
        "homeassistant.helpers.issue_registry",
        IssueSeverity=types.SimpleNamespace(ERROR="error"),
    )
    _module(
        f"{PKG}.const",
        LOGGER=logging.getLogger(PKG),
        DOMAIN="xtend_tuya",
        XTDeviceWatcherCategory=None,
        XTDeviceWatcherSpecialDevice=None,
    )
    _module(f"{PKG}.lib")
    tuya_iot = _module(f"{PKG}.lib.tuya_iot")
    tuya_iot.__path__ = [str(ROOT / "lib/tuya_iot")]
    logger = logging.getLogger(PKG)
    _module(f"{PKG}.lib.tuya_iot.openlogging", logger=logger, filter_logger=logger)
    openmq = _load(f"{PKG}.lib.tuya_iot.openmq", ROOT / "lib/tuya_iot/openmq.py")
    tuya_iot.TuyaOpenMQ = openmq.TuyaOpenMQ
    _module(f"{MANAGERS}.xt_tuya_iot_openapi", XTIOTOpenAPI=object)
    _module(f"{MANAGERS}.xt_tuya_iot_manager")
    return openmq, _load(
        f"{MANAGERS}.xt_tuya_iot_mq",
        ROOT / "multi_manager/managers/tuya_iot/xt_tuya_iot_mq.py",
    )


openmq, xt_mq = _load_mq()


class FakeClient:
    def __init__(self, mq_config):
        self.user_data = {"mqConfig": mq_config}
        self.connected = False

    def is_connected(self):
        return self.connected

    def subscribe(self, topic):
        return 0, 1

    def loop_stop(self):
        pass

    def disconnect(self):
        pass


def _queue():
    """A queue whose every config fetch returns new credentials."""
    issues = []
    multi_manager = types.SimpleNamespace(
        raise_issue=lambda **kwargs: issues.append(kwargs["translation_key"]),
        config_entry=types.SimpleNamespace(title="entry"),
    )
    mq = xt_mq.XTIOTOpenMQ(
        api=None, manager=types.SimpleNamespace(multi_manager=multi_manager)
    )
    fetched = []

    def fake_get_mqtt_config():
        fetched.append(f"password-{len(fetched)}")
        return openmq.TuyaMQConfig(
            {
                "t": int(time.time() * 1000),
                "result": {
                    "url": "ssl://example.invalid:8883",
                    "password": fetched[-1],
                    "expire_time": 7200,
                },
            }
        )

    mq._get_mqtt_config = fake_get_mqtt_config
    mq._start = lambda: FakeClient(mq.mq_config)
    return mq, fetched, issues


def _answer(mq, rc):
    mq._run_mqtt()
    client = mq.client
    client.connected = rc == SUCCESS
    mq._on_connect(client, client.user_data, None, rc)
    return client


def test_one_rejection_retries_with_new_credentials():
    mq, fetched, issues = _queue()

    _answer(mq, NOT_AUTHORIZED)
    assert not mq._stop_event.is_set()
    assert issues == []

    client = _answer(mq, SUCCESS)
    assert fetched == ["password-0", "password-1"]
    assert client.user_data["mqConfig"].password == "password-1"


def test_repeated_rejections_stop_the_queue():
    mq, fetched, issues = _queue()

    for _ in range(3):
        assert not mq._stop_event.is_set()
        _answer(mq, NOT_AUTHORIZED)

    assert len(fetched) == 3
    assert mq._stop_event.is_set()
    assert issues == ["tuya_iot_mqtt_failed_login"]


def test_successful_login_resets_the_count():
    mq, _, issues = _queue()

    for _ in range(3):
        _answer(mq, NOT_AUTHORIZED)
        client = _answer(mq, NOT_AUTHORIZED)
        client = _answer(mq, SUCCESS)
        client.connected = False
        mq.mq_config.mark_invalid()

    assert not mq._stop_event.is_set()
    assert issues == []


def test_same_credentials_are_counted_once():
    mq, _, issues = _queue()

    client = _answer(mq, NOT_AUTHORIZED)
    # paho's own reconnect can be rejected again before run() replaces the client
    for _ in range(3):
        mq._on_connect(client, client.user_data, None, NOT_AUTHORIZED)

    assert not mq._stop_event.is_set()
    assert issues == []


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for test in tests:
        try:
            test()
        except Exception as e:
            failed += 1
            print(f"FAIL {test.__name__}: {type(e).__name__}: {e}")
        else:
            print(f"ok  {test.__name__}")
    print(f"{len(tests) - failed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
