"""Self-check for TuyaOpenAPI.test_validity.

Standalone (no Home Assistant import): loads lib/tuya_iot/openapi.py by path,
the same way as tests/test_openapi_log_filter.py, and replaces the HTTP call
with canned Tuya responses.

The scenario that matters: for some accounts the validity probe
(GET /v2.0/cloud/space/child) answers 40001902 "invalid parameter" although
login succeeded and the other OpenAPI calls work. That answer must not
disable the Tuya IoT source; any other failure still must.

Run: `python tests/test_openapi_validity.py` (needs `requests`)
"""

import importlib.util
import logging
import pathlib
import sys
import types

PKG_DIR = (
    pathlib.Path(__file__).resolve().parent.parent
    / "custom_components/xtend_tuya/lib/tuya_iot"
)
PKG = "xt_tuya_iot_validity_under_test"

package = types.ModuleType(PKG)
package.__path__ = [str(PKG_DIR)]
sys.modules[PKG] = package

openlogging = types.ModuleType(f"{PKG}.openlogging")
source = (PKG_DIR / "openlogging.py").read_text(encoding="utf-8")
source = source.replace(
    "from ...const import LOGGER as logger",
    f"logger = logging.getLogger({PKG!r})",
)
exec(compile(source, str(PKG_DIR / "openlogging.py"), "exec"), openlogging.__dict__)
sys.modules[f"{PKG}.openlogging"] = openlogging

spec = importlib.util.spec_from_file_location(f"{PKG}.openapi", PKG_DIR / "openapi.py")
assert spec is not None and spec.loader is not None
openapi = importlib.util.module_from_spec(spec)
sys.modules[f"{PKG}.openapi"] = openapi
spec.loader.exec_module(openapi)


def api_answering(response):
    api = openapi.TuyaOpenAPI(
        "https://example.invalid", "access_id", "access_secret", openapi.TuyaTokenInfo()
    )
    api.get = lambda path, params=None: dict(response)
    return api


def test_success_is_valid():
    assert api_answering({"success": True, "result": []}).test_validity() is True


def test_40001902_is_accepted():
    response = {"code": 40001902, "msg": "参数不合法", "success": False}
    assert api_answering(response).test_validity() is True


def test_other_failure_is_invalid():
    response = {"code": 1010, "msg": "token invalid", "success": False}
    assert api_answering(response).test_validity() is False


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
