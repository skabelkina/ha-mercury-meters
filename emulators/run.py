#!/usr/bin/env python3
"""Run one or more Mercury TCP meter emulators configured in emulators/config.yaml."""

from __future__ import annotations

import logging
from pathlib import Path
import sys
import time
from typing import Any

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from emulators.base_emulator import BaseTcpEmulator  # noqa: E402
from emulators.mercury_v1_emulator import MercuryV1Emulator, MercuryV1MeterState  # noqa: E402
from emulators.mercury_v2_emulator import MercuryV2Emulator, MercuryV2MeterState  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def load_config(path: Path) -> dict[str, Any]:
    """Load emulator YAML config if PyYAML is available."""
    try:
        import yaml
    except ImportError:
        return {}
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def _build_emulator(entry: dict[str, Any]) -> BaseTcpEmulator:
    """Instantiate a v1 or v2 emulator from a YAML meter entry."""
    host = str(entry.get("host", "127.0.0.1"))
    port = int(entry.get("port", 9701))
    protocol = str(entry.get("protocol", "v2")).lower()

    if protocol == "v1":
        state_v1 = MercuryV1MeterState(
            address=int(entry.get("address", 12345678)),
            extended_m206=bool(entry.get("extended_m206", True)),
            voltage=float(entry.get("voltage", 231.4)),
            current=float(entry.get("current", 4.25)),
            active_power=float(entry.get("active_power", 950.0)),
        )
        return MercuryV1Emulator(host=host, port=port, state=state_v1)

    state_v2 = MercuryV2MeterState(
        model_label=str(entry.get("model", "Mercury 236")),
        phases=int(entry.get("phases", 3)),
        address=int(entry.get("address", 1)),
        password=str(entry.get("password", "111111")),
        password_encoding=entry.get("password_encoding", "hex"),
        serial_number=tuple(entry.get("serial_number", (23, 60, 12, 34))),
    )
    return MercuryV2Emulator(host=host, port=port, state=state_v2)


def main() -> None:
    """Start all configured Mercury TCP emulators until Ctrl+C."""
    cfg = load_config(Path(__file__).resolve().parent / "config.yaml")
    entries = cfg.get("meters") or [{"protocol": "v2", "port": 9701}]
    emulators = [_build_emulator(item) for item in entries]

    for emulator in emulators:
        emulator.start_background()

    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        logger.info("Shutting down Mercury emulators...")
    finally:
        for emulator in emulators:
            emulator.stop()


if __name__ == "__main__":
    main()
