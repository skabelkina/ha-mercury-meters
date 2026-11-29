[![Home Assistant Marketplace](https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg?style=for-the-badge)](https://www.home-assistant.io/integrations/marketplace/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg?style=for-the-badge)](LICENSE)

[![en](https://img.shields.io/badge/lang-en-red.svg?style=for-the-badge)](README.md)
[![ru](https://img.shields.io/badge/lang-ru-blue.svg?style=for-the-badge)](README.ru.md)

# Mercury Power Meters for Home Assistant

Custom Home Assistant integration for Incotex Mercury electricity meters over RS-485 (USB/RS-485 adapter or TCP-to-RS485 gateway). Multiple meters, including mixed models, can share a single RS-485 bus.

Requires Home Assistant 2025.6 or newer. Read-only: meter settings, clock, and relays are never modified.

## Supported Meters

| Model | Phases | Supported Measurements |
| --- | :---: | --- |
| **Mercury 200** | 1 | Voltage, current, active power, active energy, battery voltage, active tariff |
| **Mercury 206** | 1 | Same as 200 + reactive & apparent power, power factor, frequency, reactive energy, operating time |
| **Mercury 203.2TD** | 1 | Voltage, current, active/reactive/apparent power, power factor, frequency, active/reactive/daily/reverse energy, active tariff |
| **Mercury 150** | 1 | Same as 203.2TD + internal temperature |
| **Mercury 204, 208** | 1 | Same as 150 + neutral current |
| **Mercury 230, 231** | 3 | Per-phase voltage, current, active/reactive/apparent power, power factor; frequency, phase angles; active/reactive/daily/reverse energy, active tariff |
| **Mercury 234, 236, 238, 350** | 3 | Same as 230/231 + line voltages, voltage THD, per-phase active energy, internal temperature |

- **Mercury 200 / 206** use the meter's serial number as the address and do not require a password.
- **All other models** use an RS-485 address (`1`–`240`, or `0` for a single meter on the bus) and a Level 1 password (default `111111`; HEX and ASCII encodings are detected automatically).

## Entities

Meters are polled every 30 seconds. Entities are created according to the selected model and configured tariff count (`1`–`4`).

### Enabled by default
- **Voltage** (`V`), **Current** (`A`), **Active power** (`W`): single-phase or L1–L3 (plus total active power on 3-phase meters; signed on bidirectional models)
- **Power factor** and **Frequency** (`Hz`): all models except Mercury 200
- **Phase angles** (`°`, diagnostic): 3-phase models
- **Battery voltage** (`V`, diagnostic): Mercury 200 / 206
- **Active energy** (`kWh`): Total active energy, Energy tariff 1–4, plus Today energy (all models except 200 / 206), compatible with the Energy Dashboard
- **Energy tariff 1–4 offset** (`kWh`, configuration): per-tariff offset added to each tariff sensor and Total active energy

### Disabled by default
- **Apparent power** (`VA`) and **Reactive power** (`var`)
- **Line voltage** L1–L2, L2–L3, L1–L3 (`V`), **Voltage THD** (`%`, diagnostic), and **Active energy** L1–L3 (`kWh`): Mercury 234, 236, 238, 350
- **Neutral current** (`A`, diagnostic): Mercury 204, 208
- **Internal temperature** (`°C`, diagnostic): Mercury 150, 204, 208, 234, 236, 238, 350
- **Active tariff** (diagnostic): all models
- **Yesterday energy** (`kWh`), **Total reverse active energy** (`kWh`), **Total reverse reactive energy** (`kvarh`): all models except 200 / 206
- **Reactive energy** (`kvarh`, total and per-tariff): all models except Mercury 200
- **Operating time** and **Battery operating time** (`h`, diagnostic): Mercury 206

## Installation

### Home Assistant Marketplace / HACS
1. Open **Settings** → **Marketplace** (or **HACS** on Home Assistant < 2026.11).
2. Add `https://github.com/skabelkina/ha-mercury-meters` as a custom **Integration** repository.
3. Download **Mercury Power Meters** and restart Home Assistant.

### Manual
Copy `custom_components/mercury_meters` into your Home Assistant `config/custom_components/mercury_meters` directory and restart Home Assistant.

## Configuration

1. Go to **Settings** → **Devices & services** → **Add integration** → **Mercury Power Meters**.
2. In **Connection Type**, select:
   - **Serial port**: choose a detected port (`/dev/serial/by-id/...` recommended) or enter a custom path, then pick **Baud rate** (default `9600`).
   - **TCP gateway**: enter **Host** and **Port** (default `4001`, typically `4001` or `502`).
3. In **Select Meter Model**, choose your **Model**.
4. Enter the meter parameters:
   - **Name**: display name for the meter.
   - **Address**: serial number for Mercury 200 / 206, or RS-485 address (`1`–`240`, or `0` for a single meter on the bus) for other models.
   - **Tariffs**: number of active tariffs (`1`–`4`).
   - **Password** (not shown for Mercury 200 / 206): Level 1 password (default `111111`; 6 characters or `0x` + 12 hex digits).
5. To add more meters on the same bus, click **Add meter** on the integration page. Use **Reconfigure** on the bus entry to change connection settings, or **Reconfigure meter** on a meter to update its settings (leave **New password** blank to keep the current password).

## Development

TCP meter emulators for local testing are in `emulators/` (configured in `emulators/config.yaml`):

```bash
python3 emulators/run.py
```

Default emulated meters:
- `127.0.0.1:9701` (Mercury 236, 3-phase, address `1`, HEX password `111111`)
- `127.0.0.1:9702` (Mercury 206, 1-phase, address `12345678`, no password)
- `127.0.0.1:9703` (Mercury 203.2TD, 1-phase, address `20`, ASCII password `111111`)

Linting and tests:

```bash
ruff check .
pytest --cov=custom_components.mercury_meters --cov-report=term-missing
```

Official Incotex protocol specifications are in `docs/`.
