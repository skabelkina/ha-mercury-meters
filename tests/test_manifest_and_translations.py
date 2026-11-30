"""Static integrity checks for manifest, HACS config, specs, icons, and translations."""

from __future__ import annotations

import json
from pathlib import Path
import struct

from custom_components.mercury_meters.device_specs import METER_REGISTRY, MeterModel
from custom_components.mercury_meters.number import NUMBER_DESCRIPTIONS

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPONENT_DIR = REPO_ROOT / "custom_components" / "mercury_meters"


def _flatten_keys(obj: dict, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for key, value in obj.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            keys |= _flatten_keys(value, full)
        else:
            keys.add(full)
    return keys


def test_manifest_and_hacs_json() -> None:
    manifest = json.loads((COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "mercury_meters"
    assert manifest["name"] == "Mercury Power Meters"
    assert manifest["config_flow"] is True
    assert manifest["integration_type"] == "hub"
    assert manifest["iot_class"] == "local_polling"
    assert "ha-mercury-meters" in manifest["documentation"]
    assert "ha-mercury-meters" in manifest["issue_tracker"]
    assert "usb" in manifest["dependencies"]
    assert "serialx" in manifest["loggers"]
    assert "serialx" in manifest["requirements"][0]
    assert all("pyserial" not in req for req in manifest["requirements"])
    assert {
        "version",
        "documentation",
        "issue_tracker",
        "categories",
        "codeowners",
        "dependencies",
    } <= set(manifest)

    hacs = json.loads((REPO_ROOT / "hacs.json").read_text(encoding="utf-8"))
    allowed_hacs_keys = {
        "name",
        "homeassistant",
        "content_in_root",
        "zip_release",
        "filename",
        "hide_default_branch",
        "hacs",
        "persistent_directory",
    }
    assert hacs["name"] == "Mercury Power Meters"
    assert hacs["homeassistant"] == "2026.5.0"
    assert set(hacs.keys()).issubset(allowed_hacs_keys)
    assert not (COMPONENT_DIR / "strings.json").exists()
    assert not (REPO_ROOT / "info.md").exists()


def test_meter_registry_and_translations_complete_and_in_sync() -> None:
    en = json.loads(
        (COMPONENT_DIR / "translations" / "en.json").read_text(encoding="utf-8")
    )
    ru = json.loads(
        (COMPONENT_DIR / "translations" / "ru.json").read_text(encoding="utf-8")
    )
    icons = json.loads((COMPONENT_DIR / "icons.json").read_text(encoding="utf-8"))

    # Every MeterModel must be registered and translated
    all_models = {m.value for m in MeterModel}
    assert len(all_models) == 12
    assert set(METER_REGISTRY.keys()) == set(MeterModel)
    assert set(en["selector"]["meter_model"]["options"].keys()) == all_models

    # en.json and ru.json must have identical key trees
    assert _flatten_keys(en) == _flatten_keys(ru)

    # Every sensor description across all 12 models must have a 1:1 translation key
    all_sensor_keys = {
        desc.translation_key
        for spec in METER_REGISTRY.values()
        for desc in spec.sensors
    }
    sensor_translations = en["entity"]["sensor"]
    assert all_sensor_keys == set(sensor_translations.keys())

    # Every spec must have unique sensor keys
    for model, spec in METER_REGISTRY.items():
        keys = [desc.key for desc in spec.sensors]
        assert len(keys) == len(set(keys)), f"Duplicate sensor key in {model}"

    # Number translations
    number_translations = en["entity"]["number"]
    number_keys = {desc.translation_key for desc in NUMBER_DESCRIPTIONS}
    assert len(number_keys) == 4
    assert number_keys == set(number_translations.keys())

    # Every icon key must correspond to a valid sensor translation_key
    icon_keys = set(icons["entity"]["sensor"].keys())
    assert icon_keys.issubset(all_sensor_keys)


def _read_png_info(path: Path) -> tuple[int, int, int]:
    """Return ``(width, height, color_type)`` from a PNG IHDR chunk."""
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a valid PNG"
    assert raw[12:16] == b"IHDR", f"{path.name} missing IHDR chunk"
    width, height = struct.unpack(">II", raw[16:24])
    color_type = raw[25]
    return width, height, color_type


def test_brand_assets() -> None:
    """Verify local brand/ icons and logos comply with HA 2026.3+ specs."""
    brand_dir = COMPONENT_DIR / "brand"
    assert brand_dir.is_dir()

    for name, expected_size in (
        ("icon.png", 256),
        ("dark_icon.png", 256),
        ("icon@2x.png", 512),
        ("dark_icon@2x.png", 512),
    ):
        w, h, color_type = _read_png_info(brand_dir / name)
        assert (w, h) == (expected_size, expected_size)
        assert color_type == 6  # RGBA (transparent background)

    logo_w, logo_h, logo_ct = _read_png_info(brand_dir / "logo.png")
    assert logo_ct == 6
    assert logo_w > logo_h
    assert 128 <= min(logo_w, logo_h) <= 256

    dark_logo = _read_png_info(brand_dir / "dark_logo.png")
    assert dark_logo == (logo_w, logo_h, 6)

    for name in ("logo@2x.png", "dark_logo@2x.png"):
        w2, h2, ct2 = _read_png_info(brand_dir / name)
        assert ct2 == 6
        assert (w2, h2) == (logo_w * 2, logo_h * 2)
        assert 256 <= min(w2, h2) <= 512
