# IJAI Vacuum for Home Assistant

Custom integration for the **Xiaomi Robot Vacuum-Mop 2S** (`ijai.vacuum.v19`, XMSTJQR2S) with the **real live map**:
see where the robot is, tap rooms on the map and start cleaning right from your dashboard.

[Русская версия ниже](#по-русски)

> **Status: beta (0.1.2).** The protocol, cloud login and map decoding are verified on a real robot; the Home Assistant integration itself is new — please report issues.

## Features

| | |
|---|---|
| Setup | Xiaomi account login **by QR code** (Mi Home app) — your password never reaches Home Assistant. Then pick the robot from the account. Nothing is hard-coded. |
| Vacuum entity | start / pause / resume / stop / return to dock / locate, fan speed |
| Rooms | service `ijai_vacuum.clean_rooms` (room ids or names) and one **"Clean ⟨room⟩"** button per room |
| Sensors | battery, status, cleaning area, cleaning time, cleaning type, installed container, status code, map update time, consumables (main brush, side brush, filter, mop pad: % and hours left) |
| Settings | cleaning mode (vacuum / vacuum+mop / mop), suction power, water flow, second pass |
| Map | `image` entity (works in any picture card) **and** the interactive Lovelace card `custom:ijai-vacuum-map-card` |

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
Zoom with the wheel or a pinch, drag to pan, double-click to fit. Tap rooms to select them, then
press **Clean N rooms**. While cleaning the card shows Pause / Resume and Dock, the robot's
position and heading, its path and the area already cleaned.

### How it talks to the robot

| What | Channel | Why |
|---|---|---|
| Status, battery, settings, consumables | **local network** (miIO, UDP 54321), Xiaomi Cloud as fallback | fast, works without internet |
| Commands | **Xiaomi Cloud** | on firmware 4.3.x the robot acknowledges local commands but does not execute them |
| Map | **Xiaomi Cloud** | the robot uploads the map to the cloud only; every 5–10 s while cleaning |

So the map and commands need internet; status keeps working locally. When the Xiaomi session
expires, Home Assistant asks you to log in again (Repairs → re-authenticate).

### Verified on a real robot

Firmware 4.3.3_0081: status, map, room cleaning, pause, resume, return to dock, consumables.
**Not yet verified**: whole-home cleaning (`vacuum.start` from idle), stop, locate, changing mode /
suction / water / second pass. They are sent as defined in the device's MIoT spec. Zone and spot
cleaning, room editing and virtual walls editing are not implemented. Map reset/delete commands are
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

Room ids and names are in the vacuum entity's `rooms` attribute.

## Privacy and security

* Xiaomi password: never asked for, never stored. Login by QR code.
* Stored in the config entry: the Xiaomi Cloud session and the robot's local token (needed for LAN status).
* Tokens are not written to logs.

## Credits

Map decryption and protobuf schema: [`vacuum-map-parser-ijai`](https://pypi.org/project/vacuum-map-parser-ijai/) (Apache-2.0).
Not affiliated with Xiaomi.

---

## По-русски

Интеграция для **Xiaomi Robot Vacuum-Mop 2S** (`ijai.vacuum.v19`) с **живой картой**: где сейчас робот,
выбор комнат нажатием на карте и запуск уборки прямо с панели Home Assistant.

**Установка:** HACS → ⋮ → «Пользовательские репозитории» → адрес репозитория, категория «Интеграция» →
установить «IJAI Vacuum» → перезапустить HA → «Добавить интеграцию» → «IJAI Vacuum» → отсканировать
QR-код приложением Mi Home → выбрать робота.

**Что появится:** пылесос (старт, пауза, на базу, мощность), датчики (заряд, статус, площадь и время уборки,
расходники), настройки (режим, мощность, вода, повторный проход), кнопки «Убрать: ⟨комната⟩», сервис
`ijai_vacuum.clean_rooms`, картинка карты и интерактивная карточка.

**Карточка карты без кода:** «Изменить панель» → «Добавить карточку» → на вкладке «Объекты» выберите
робота — карта будет в «Предложениях» (раздел «Сообщество»); или найдите «Карта робота-пылесоса (IJAI)»
на вкладке «Карточки». Робот, заголовок и высота карты настраиваются в визуальном редакторе.

**Связь:** статус — по локальной сети; команды и карта — через Xiaomi Cloud (локальные команды прошивка
4.3.x принимает, но не выполняет). Пароль Xiaomi не запрашивается и не хранится.

**Проверено на роботе:** статус, карта, уборка комнат, пауза, продолжить, на базу, расходники.
**Не проверено:** уборка всей квартиры, стоп, поиск робота, смена режима/мощности/воды/повторного прохода.
