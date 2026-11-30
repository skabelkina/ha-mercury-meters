<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/skabelkina/ha-mercury-meters/main/custom_components/mercury_meters/brand/dark_logo.png">
  <img alt="Mercury Power Meters" src="https://raw.githubusercontent.com/skabelkina/ha-mercury-meters/main/custom_components/mercury_meters/brand/logo.png" width="220">
</picture>

# Mercury Power Meters for Home Assistant

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=skabelkina&repository=ha-mercury-meters&category=integration)
[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mercury_meters)

<p><a href="#en">🇬🇧 English version below ↓</a></p>

</div>

---

<a id="ru"></a>

## Интеграция счётчиков Меркурий для Home Assistant

Интеграция Home Assistant для электросчётчиков **Инкотекс Меркурий** по RS-485 (USB-RS485 адаптер или TCP-RS485 шлюз). На одной шине могут работать несколько счётчиков, в том числе разных моделей.

Требуется Home Assistant 2025.6+. Только чтение: настройки, часы и реле счётчика не изменяются.

> [!NOTE]
> Это неофициальная пользовательская интеграция, не аффилированная с компанией Инкотекс.

### Поддерживаемые счётчики

| Модель | Фазы | Поддерживаемые показатели |
| --- | :---: | --- |
| **Меркурий 200** | 1 | Напряжение, ток, активная мощность, активная энергия, напряжение батареи, текущий тариф |
| **Меркурий 206** | 1 | Как 200 + реактивная и полная мощность, коэффициент мощности, частота сети, реактивная энергия, время наработки |
| **Меркурий 203.2TD** | 1 | Напряжение, ток, активная/реактивная/полная мощность, коэффициент мощности, частота сети, активная/реактивная/суточная/обратная энергия, текущий тариф |
| **Меркурий 150** | 1 | Как 203.2TD + внутренняя температура |
| **Меркурий 204, 208** | 1 | Как 150 + ток в нейтрали |
| **Меркурий 230, 231** | 3 | Пофазные напряжение, ток, активная/реактивная/полная мощность, коэффициент мощности; частота сети, углы между фазами; активная/реактивная/суточная/обратная энергия, текущий тариф |
| **Меркурий 234, 236, 238, 350** | 3 | Как 230/231 + линейные напряжения, коэффициент гармоник напряжения, пофазная активная энергия, внутренняя температура |

- **Меркурий 200 / 206**: адрес — серийный номер счётчика, пароль не требуется.
- **Остальные модели**: адрес RS-485 (`1`–`240`, либо `0` для одного счётчика на шине) и пароль уровня 1 (по умолчанию `111111`; 6 символов или `0x` + 12 hex; кодировка HEX / ASCII определяется автоматически).

### Установка и настройка

- **Marketplace / HACS**: нажмите кнопку **Open Repository in Marketplace** выше (или добавьте `https://github.com/skabelkina/ha-mercury-meters` вручную), установите и перезапустите HA.
- **Вручную**: скопируйте `custom_components/mercury_meters` в `config/custom_components/mercury_meters` и перезапустите HA.
- **Подключение**: нажмите **Add Integration** выше (или добавьте **Mercury Power Meters** в **Устройства и службы**):
  - **Последовательный порт**: путь к устройству (например, `/dev/serial/by-id/...` или `/dev/ttyUSB0`), `8N1`, скорость по умолчанию `9600` (`300`–`115200`).
  - **TCP-шлюз** (Moxa NPort, Elfin EW11/EE11, USR-TCP232, Waveshare и аналоги): хост и порт (по умолчанию `4001`; режим прозрачного TCP-сервера, не Modbus TCP).
  - Дополнительные счётчики на ту же шину добавляются через **Добавить счётчик**; параметры шины и счётчиков меняются через **Перенастроить** и **Изменить счётчик**.

### Сущности

Опрос каждые 30 секунд. Набор сущностей зависит от модели и количества тарифов (`1`–`4`).

#### Включены по умолчанию
- **Напряжение** (`В`), **Ток** (`А`), **Активная мощность** (`Вт`): однофазные или L1–L3 (плюс суммарная на трёхфазных; со знаком на двунаправленных моделях)
- **Коэффициент мощности** и **Частота сети** (`Гц`): все модели, кроме 200
- **Углы между фазами** (`°`, диагностические): трёхфазные модели
- **Напряжение батареи** (`В`, диагностический): 200 / 206
- **Активная энергия** (`кВт⋅ч`): суммарная, тарифы 1–4, за сегодня (кроме 200 / 206) — совместимо с панелью «Энергия»
- **Смещение энергии (Тариф 1–4)** (`кВт⋅ч`, конфигурация): поправка по тарифу, прибавляется к тарифу и суммарной активной энергии без переподключения шины

<details>
<summary><strong>Отключены по умолчанию</strong></summary>

- **Полная мощность** (`ВА`) и **Реактивная мощность** (`вар`)
- **Линейные напряжения** L1–L2, L2–L3, L1–L3 (`В`), **Коэффициент гармоник напряжения** (`%`, диагностические) и **Активная энергия** L1–L3 (`кВт⋅ч`): 234, 236, 238, 350
- **Ток в нейтрали** (`А`, диагностический): 204, 208
- **Внутренняя температура** (`°C`, диагностический): 150, 204, 208, 234, 236, 238, 350
- **Текущий тариф** (диагностический): все модели
- **Энергия за вчера** (`кВт⋅ч`), **Обратная активная энергия** (`кВт⋅ч`), **Обратная реактивная энергия** (`квар⋅ч`): все модели, кроме 200 / 206
- **Реактивная энергия** (`квар⋅ч`, суммарная и по тарифам): все модели, кроме 200
- **Время наработки** и **Время работы от батареи** (`ч`, диагностические): 206

</details>

---

<a id="en"></a>

## Mercury Power Meters for Home Assistant

Home Assistant integration for **Incotex Mercury** electricity meters over RS-485 (USB/RS-485 adapter or transparent TCP-to-RS485 gateway). Multiple meters, including mixed models, can share one RS-485 bus.

Requires Home Assistant 2025.6+. Read-only: meter settings, clock, and relays are never modified.

> [!NOTE]
> This is an unofficial community integration and is not affiliated with or endorsed by Incotex.

### Supported Meters

| Model | Phases | Supported Measurements |
| --- | :---: | --- |
| **Mercury 200** | 1 | Voltage, current, active power, active energy, battery voltage, active tariff |
| **Mercury 206** | 1 | Same as 200 + reactive & apparent power, power factor, frequency, reactive energy, operating time |
| **Mercury 203.2TD** | 1 | Voltage, current, active/reactive/apparent power, power factor, frequency, active/reactive/daily/reverse energy, active tariff |
| **Mercury 150** | 1 | Same as 203.2TD + internal temperature |
| **Mercury 204, 208** | 1 | Same as 150 + neutral current |
| **Mercury 230, 231** | 3 | Per-phase voltage, current, active/reactive/apparent power, power factor; frequency, phase angles; active/reactive/daily/reverse energy, active tariff |
| **Mercury 234, 236, 238, 350** | 3 | Same as 230/231 + line voltages, voltage THD, per-phase active energy, internal temperature |

- **Mercury 200 / 206**: address is the meter serial number; no password required.
- **All other models**: RS-485 address (`1`–`240`, or `0` for a single meter on the bus) and Level 1 password (default `111111`; 6 chars or `0x` + 12 hex digits; HEX / ASCII encoding detected automatically).

### Installation & Configuration

- **Marketplace / HACS**: click **Open Repository in Marketplace** above (or add `https://github.com/skabelkina/ha-mercury-meters` manually), download, and restart HA.
- **Manual**: copy `custom_components/mercury_meters` into `config/custom_components/mercury_meters` and restart HA.
- **Setup**: click **Add Integration** above (or add **Mercury Power Meters** under **Devices & services**):
  - **Serial port**: device path (e.g. `/dev/serial/by-id/...` or `/dev/ttyUSB0`), `8N1`, default `9600` baud (`300`–`115200`).
  - **TCP gateway** (Moxa NPort, Elfin EW11/EE11, USR-TCP232, Waveshare, etc.): host and port (default `4001`; transparent/raw TCP server mode, not Modbus TCP).
  - Add more meters on the same bus via **Add meter**; update settings via **Reconfigure** and **Reconfigure meter**.

### Entities

Polled every 30 seconds. Entities depend on the model and configured tariff count (`1`–`4`).

#### Enabled by default
- **Voltage** (`V`), **Current** (`A`), **Active power** (`W`): single-phase or L1–L3 (plus total on 3-phase meters; signed on bidirectional models)
- **Power factor** and **Frequency** (`Hz`): all models except 200
- **Phase angles** (`°`, diagnostic): 3-phase models
- **Battery voltage** (`V`, diagnostic): 200 / 206
- **Active energy** (`kWh`): total, tariffs 1–4, today (except 200 / 206) — Energy Dashboard compatible
- **Energy tariff 1–4 offset** (`kWh`, configuration): per-tariff offset added to tariff and total active energy live without reconnecting the bus

<details>
<summary><strong>Disabled by default</strong></summary>

- **Apparent power** (`VA`) and **Reactive power** (`var`)
- **Line voltage** L1–L2, L2–L3, L1–L3 (`V`), **Voltage THD** (`%`, diagnostic), and **Active energy** L1–L3 (`kWh`): 234, 236, 238, 350
- **Neutral current** (`A`, diagnostic): 204, 208
- **Internal temperature** (`°C`, diagnostic): 150, 204, 208, 234, 236, 238, 350
- **Active tariff** (diagnostic): all models
- **Yesterday energy** (`kWh`), **Total reverse active energy** (`kWh`), **Total reverse reactive energy** (`kvarh`): all models except 200 / 206
- **Reactive energy** (`kvarh`, total and per-tariff): all models except 200
- **Operating time** and **Battery operating time** (`h`, diagnostic): 206

</details>

---

## Development

TCP meter emulators for local testing are in `emulators/` (configured in `emulators/config.yaml`):

```bash
python3 emulators/run.py
```

Default emulated meters:
- `127.0.0.1:9701` — Mercury 236 (3-phase, address `1`, HEX password `111111`)
- `127.0.0.1:9702` — Mercury 206 (1-phase, address `12345678`, no password)
- `127.0.0.1:9703` — Mercury 203.2TD (1-phase, address `20`, ASCII password `111111`)

Linting, formatting, and tests:

```bash
ruff check .
ruff format --check .
pytest --cov=custom_components.mercury_meters --cov-report=term-missing
```

Official Incotex protocol specifications are in `docs/`.

---

Licensed under the [Apache License 2.0](LICENSE).
