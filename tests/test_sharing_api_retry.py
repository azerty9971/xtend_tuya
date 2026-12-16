"""Self-check for the Tuya Sharing API retry on code 1108.

Standalone (no Home Assistant import): loads
multi_manager/managers/tuya_sharing/xt_tuya_sharing_api.py by path, with its
package-relative import of LOGGER and XT_RETRY_FAILED_CALLS_NUMBER replaced by
stand-ins, and drives XTSharingAPI with a fake HTTP session.

The scenario that matters: Tuya's sharing cloud intermittently answers a valid
request with code 1108 "uri path invalid", and the same request succeeds when
sent again. Without a retry, one such answer during setup aborts the whole
config entry (issue #1174).

Requires the tuya-device-sharing-sdk package (tuya_sharing).
Run: `python tests/test_sharing_api_retry.py`
"""

import importlib.util
import pathlib
import re
import sys
import tempfile
import time

MODULE = (
    pathlib.Path(__file__).resolve().parent.parent
    / "custom_components/xtend_tuya/multi_manager/managers/tuya_sharing"
    / "xt_tuya_sharing_api.py"
)
RETRIES = 5

src = MODULE.read_text(encoding="utf-8")
src, replaced = re.subn(
    r"from \.\.\.\.const import \(\s*LOGGER,\s*XT_RETRY_FAILED_CALLS_NUMBER,\s*\)",
    "import logging\n"
    "LOGGER = logging.getLogger('xt_sharing_api_test')\n"
    f"XT_RETRY_FAILED_CALLS_NUMBER = {RETRIES}",
    src,
)
assert replaced == 1, "could not replace the const import"
standalone = pathlib.Path(tempfile.mkdtemp()) / "xt_sharing_api_standalone.py"
standalone.write_text(src, encoding="utf-8")
spec = importlib.util.spec_from_file_location("xt_sharing_api", standalone)
assert spec is not None and spec.loader is not None
api_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api_mod)

# Results are not encrypted in this test, and retries must not really wait.
api_mod._aex_gcm_decrypt = lambda data, secret: data
api_mod.time.sleep = lambda seconds: None

ERR_1108 = {"code": 1108, "msg": "uri path invalid", "success": False}
ERR_TOKEN = {"code": 1010, "msg": "token invalid", "success": False}
OK = {"success": True, "result": '{"ok": 1}'}


class FakeResponse:
    ok = True

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return dict(self.payload)


class FakeSession:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = 0

    def request(self, method, url, **kwargs):
        self.calls += 1
        return FakeResponse(self.payloads.pop(0))


def make_api(payloads):
    token = api_mod.XTSharingTokenInfo(
        {
            "t": int(time.time() * 1000),
            "expire_time": 7200,
            "access_token": "access",
            "refresh_token": "refresh",
            "uid": "uid",
        }
    )
    api = api_mod.XTSharingAPI(
        token, "client_id", "user_code", "https://example.invalid", None
    )
    api.session = FakeSession(payloads)
    return api


def test_1108_once_then_success():
    api = make_api([ERR_1108, OK])
    ret = api.get("/v1.1/m/life/device/specifications")
    assert ret["success"] is True and ret["result"] == {"ok": 1}, ret
    assert api.session.calls == 2, api.session.calls


def test_1108_every_time_gives_up():
    api = make_api([ERR_1108] * (RETRIES + 5))
    try:
        api.get("/v1.0/m/life/users/homes")
    except Exception as e:
        assert "1108" in str(e), e
    else:
        raise AssertionError("expected an exception once retries ran out")
    assert api.session.calls == RETRIES + 1, api.session.calls


def test_other_error_not_retried():
    api = make_api([ERR_TOKEN, OK])
    try:
        api.get("/v1.0/m/life/users/homes")
    except Exception:
        pass
    else:
        raise AssertionError("code 1010 must not be retried")
    assert api.session.calls == 1, api.session.calls


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {str(e)[:200]}")
    sys.exit(1 if failed else 0)
