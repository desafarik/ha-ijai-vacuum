# IJAI Vacuum for Home Assistant

Custom integration for the **Xiaomi Robot Vacuum-Mop 2S** (`ijai.vacuum.v19`, XMSTJQR2S) with the **real live map**:
see where the robot is, tap rooms on the map and start cleaning right from your dashboard.

[Русская версия ниже](#по-русски)

> **Status: beta (0.2.0).** The protocol, cloud login and map decoding are verified on a real robot; the Home Assistant integration itself is new — please report issues.

## Features

| | |
|---|---|
| Setup | Xiaomi account login **by QR code** (Mi Home app) — your password never reaches Home Assistant. Then pick the robot from the account. Nothing is hard-coded. |
| Vacuum entity | start / pause / resume / stop / return to dock / locate, fan speed |
| Rooms | service `ijai_vacuum.clean_rooms` (room ids or names, cleaned in the given order) and one **"Clean ⟨room⟩"** button per room |
| Zone and point | services `ijai_vacuum.clean_zone` and `ijai_vacuum.goto`; or draw a zone / tap a point on the map card |
| Per-room settings | service `ijai_vacuum.set_room_settings` (mode, suction, water, second pass per room) and a *Room settings* switch |
| Sensors | battery, status, cleaning area, cleaning time, cleaning type, installed container, status code, map update time, consumables (main brush, side brush, filter, mop pad: % and hours left), last cleaning, cleanings in 30 days, area and duration of the last cleaning |
| Settings | cleaning mode (vacuum / vacuum+mop / mop), suction power, water flow, second pass, carpet boost, voice volume, do not disturb (on/off, from, until) |
| Maintenance | *Reset* buttons for main brush, side brush, filter, mop pad (after replacing them) |
| Map | `image` entity with room names (works in any picture card) **and** the interactive Lovelace card `custom:ijai-vacuum-map-card` |
| Diagnostics | Settings → Devices → robot → ⋮ → *Download diagnostics*: state, capabilities and map summary with tokens, ids, MAC and IPs removed. Attach it to bug reports. |

### Map card

No YAML needed: **Edit dashboard → Add card**, pick your robot under *Entities* — the map is offered
under *Suggestions → Community* — or find **Robot vacuum map (IJAI)** under *Cards*. The robot, title,
header and map height are set in the visual editor.

The card is served by the integration itself — no separate resource to install. YAML, if you prefer:

```yaml
type: custom:ijai-vacuum-map-card
entity: vacuum.robot_vacuum   # your vacuum entity
height: 420                    # optional, px
title: Robot                   # optional
show_header: true              # optional
```
Zoom with the wheel or a pinch, drag to pan, double-click (mouse) or ⤢ to fit. Three modes:

* **Rooms**: tap rooms to select them (numbers show the cleaning order), then **Clean N rooms**.
* **Zone**: drag on the map to draw a rectangle, then **Clean zone**.
* **Point**: tap where the robot should go, then **Go here**.

While cleaning the card shows Pause / Resume and Dock, the robot's position and heading, its path,
the area already cleaned and the active zone.

### How it talks to the robot

| What | Channel | Why |
|---|---|---|
| Status, battery, settings, consumables | **local network** (miIO, UDP 54321), Xiaomi Cloud as fallback | fast, works without internet |
| Commands | **Xiaomi Cloud** | on firmware 4.3.x the robot acknowledges local commands but does not execute them |
| Map | **Xiaomi Cloud** | the robot uploads the map to the cloud only; every 5–10 s while cleaning |

So the map and commands need internet; status keeps working locally. When the Xiaomi session
expires, Home Assistant asks you to log in again (Repairs → re-authenticate).

### Verified on a real robot

Firmware 4.3.3_0081, read: status, map, consumables, carpet boost, volume, do-not-disturb, room
settings, cleaning history. Commands go through Xiaomi Cloud; the robot acknowledged room cleaning
in earlier tests. **Not yet verified on the robot from Home Assistant**: every command and setting
(cleaning, pause, dock, zone, point, mode / suction / water, consumable reset, volume, DND, room
settings). They are sent exactly as the vendor app does (MIoT spec + app plugin). Xiaomi Cloud keeps only
the end time of past cleanings; the area and duration of the last cleaning are remembered by the
integration. Room editing and virtual walls editing are not implemented. Map reset/delete commands are
never sent.

## Installation

### HACS

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/desafarik/ha-ijai-vacuum`, category **Integration**.
2. Install **IJAI Vacuum**, restart Home Assistant.
3. Settings → Devices & services → **Add integration** → *IJAI Vacuum*.
4. Scan the QR code with Mi Home (Profile → scanner) and confirm. Choose the robot.

### Manual

Copy `custom_components/ijai_vacuum` into your `config/custom_components/` and restart.

### Options

*Configure* on the integration lets you override the robot's IP address. The cloud sometimes reports a
stale address; the integration also accepts replies from another address of the same robot.

## Services

```yaml
action: ijai_vacuum.clean_rooms
target:
  entity_id: vacuum.robot_vacuum
data:
  rooms: [10, 13]        # or names: ["Kitchen", "Hall"]
```

```yaml
action: ijai_vacuum.clean_zone          # corners in map metres
target: { entity_id: vacuum.robot_vacuum }
data: { x1: -1.2, y1: 0.5, x2: 1.0, y2: 2.4 }

action: ijai_vacuum.goto
target: { entity_id: vacuum.robot_vacuum }
data: { x: 0.8, y: 1.6 }

action: ijai_vacuum.set_room_settings
target: { entity_id: vacuum.robot_vacuum }
data: { rooms: ["Kitchen"], mode: sweep_mop, suction: turbo, water: high, repeat: true }
```

Room ids and names are in the vacuum entity's `rooms` attribute, per-room settings in `room_settings`.
Map coordinates are the map's own metres; the easiest way to get a zone is to draw it on the card.

## Privacy and security

* Xiaomi password: never asked for, never stored. Login by QR code.
* Stored in the config entry: the Xiaomi Cloud session and the robot's local token (needed for LAN status).
* Tokens are not written to logs.

## Credits

Map decryption and protobuf schema: [`vacuum-map-parser-ijai`](https://pypi.org/project/vacuum-map-parser-ijai/) (Apache-2.0).
Map labels use a subset of [DejaVu Sans](https://dejavu-fonts.github.io/) (license in `custom_components/ijai_vacuum/fonts/LICENSE_DEJAVU`).
Not affiliated with Xiaomi.

---

## По-русски

Интеграция для **Xiaomi Robot Vacuum-Mop 2S** (`ijai.vacuum.v19`) с **живой картой**: где сейчас робот,
выбор комнат нажатием на карте и запуск уборки прямо с панели Home Assistant.

**Установка:** HACS → ⋮ → «Пользовательские репозитории» → адрес репозитория, категория «Интеграция» →
установить «IJAI Vacuum» → перезапустить HA → «Добавить интеграцию» → «IJAI Vacuum» → отсканировать
QR-код приложением Mi Home → выбрать робота.

**Что появится:** пылесос (старт, пауза, на базу, мощность), датчики (заряд, статус, площадь и время уборки,
расходники, последняя уборка, уборок за 30 дней, площадь и длительность последней уборки), настройки
(режим, мощность, вода, повторный проход, усиление на коврах, громкость, «не беспокоить» с/до),
кнопки «Убрать: ⟨комната⟩» и «Сбросить ⟨расходник⟩», службы `clean_rooms`, `clean_zone`, `goto`,
`set_room_settings` (свои настройки для каждой комнаты), картинка карты с названиями комнат,
интерактивная карточка и файл диагностики без токенов и адресов.

**Карточка:** три режима — «Комнаты» (номера показывают порядок уборки), «Зона» (нарисуйте прямоугольник
пальцем) и «Точка» (нажмите, куда ехать).

**Карточка карты без кода:** «Изменить панель» → «Добавить карточку» → на вкладке «Объекты» выберите
робота — карта будет в «Предложениях» (раздел «Сообщество»); или найдите «Карта робота-пылесоса (IJAI)»
на вкладке «Карточки». Робот, заголовок и высота карты настраиваются в визуальном редакторе.

**Связь:** статус — по локальной сети; команды и карта — через Xiaomi Cloud (локальные команды прошивка
4.3.x принимает, но не выполняет). Пароль Xiaomi не запрашивается и не хранится.

**Проверено на роботе (чтение):** статус, карта, расходники, ковры, громкость, «не беспокоить»,
настройки комнат, история. **Не проверено из Home Assistant:** все команды и изменение настроек — они
отправляются так же, как это делает приложение Mi Home.
