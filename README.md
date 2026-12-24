# Enecsys Gateway Integration (fork)

![Banner](images/banner.png)

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Maintenance](https://img.shields.io/badge/Maintained%3F-yes-green.svg)](https://github.com/TheWesseh/enecsys-gateway)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.1.0-blue)](https://www.home-assistant.io/)

> **Fork notice:** this is a fork of
> [lifeandfate1/enecsys-gateway](https://github.com/lifeandfate1/enecsys-gateway)
> with extra sensors and a more robust message decoder. Both use the domain
> `enecsys_gateway`, so **only one of them can be installed at a time**.

A local-only Home Assistant integration that acts as a "resurrection" server for the defunct **Enecsys Gen 1 Gateway**. It listens for incoming data, automatically decodes the proprietary format, and creates sensors for your solar inverters.

## 🌟 Features

- **Zero Cloud Dependency:** Runs entirely on your local Home Assistant instance.
- **Automatic Discovery:** Just plug it in; sensors appear as soon as data arrives.
- **Total System Power:** Sums all inverters into `Total System Power` (DC) and `Total AC Power`.
- **Detailed Sensors:** Per microinverter: DC/AC power, voltage, temperature, lifetime energy, efficiency, frequency, status, mode and last-seen time.
- **Energy Dashboard ready:** *Lifetime Energy* uses the counter inside each inverter, so no helper is needed.

## 🔀 What's different in this fork

- New per-inverter sensors: **AC Power, Lifetime Energy (kWh), Efficiency, Frequency, Status, Mode, Last Seen**.
- New **Total AC Power** sensor next to the existing total.
- **Lifetime Energy** is a `total_increasing` kWh sensor taken from the inverter itself. It survives Home Assistant restarts and outages, unlike the Riemann-sum helper used by the original.
- Inverters that report **0 V** (no grid) are no longer dropped; they appear with Mode `no_grid`, so a fault is visible instead of hidden.
- **Stale handling:** an inverter that has been silent for 15 minutes reports 0 W and its other measurements become `unavailable`; Lifetime Energy and Last Seen keep their last value. The totals only count inverters that reported recently. The original keeps the last value forever, which inflates the totals and the energy integral overnight.
- **Decoder fixes:**
  - messages are buffered per line, so a message split over two TCP packets is no longer lost;
  - the 2-character checksum is no longer decoded as payload;
  - only measurement messages are accepted;
  - the efficiency field is read from the correct offset;
  - the first message of a newly discovered inverter is no longer lost.
- The decoder lives in its own module (`protocol.py`) and can be tested without Home Assistant.
- Smaller fixes: `ConfigEntryNotReady` when the port is busy, no leaked dispatcher connections on reload.

## ℹ️ How it Works

This integration runs a lightweight TCP server inside Home Assistant. Your physical gateway sends its data to this server instead of the dead Enecsys cloud.

![Architecture Diagram](images/diagram.png)

## 📥 Installation

### 1. Install via HACS

If the original integration is installed, remove it first (remove its repository from HACS, but keep the Home Assistant config entry). Both share the domain `enecsys_gateway`. Your existing entities should keep working, because their unique IDs have not changed.

1. Open **HACS** > **Integrations**.
2. Click the menu (3 dots) > **Custom repositories**.
3. Add the URL: `https://github.com/TheWesseh/enecsys-gateway`
4. Category: **Integration**.
5. Click **Add** then **Download**.
6. **Restart Home Assistant** (a full restart, not just a reload).

Requires a reasonably recent Home Assistant. The new sensors use features from 2023.3 onwards; older versions are untested.

### 2. Add Integration (UI)

1. Go to **Settings** > **Devices & Services**.
2. Click **+ Add Integration**.
3. Search for **Enecsys Gateway**.
4. Enter the listening port (Default: `5040`).
5. Click **Submit**.

## 🔌 Hardware Setup (Physical Gateway)

You must redirect your physical Enecsys Gateway to talk to your Home Assistant IP address.

1. Find your **Home Assistant IP address**.
2. Log into your **Enecsys Gateway** web interface (default: `admin`/`password`).
3. Navigate to **Connection Settings** (or Remote Server).
4. Set the **Server URL** to your Home Assistant IP.
5. Set the **Port** to `5040` (or whatever you configured in the previous step).
6. **Save and Reboot** the Gateway.

---

## ⚡ Energy Dashboard Setup

Each inverter exposes a **Lifetime Energy** sensor (kWh). No helper is required.

1. Go to **Settings** > **Dashboards** > **Energy**.
2. Under **Solar Production**, click **Add Solar Production**.
3. Select the **Lifetime Energy** sensor of an inverter, for example `sensor.enecsys_05f6f23b_lifetime_energy`.
4. Repeat for every inverter, then click **Save**.

If you prefer a single sensor for the whole system, create a helper of type **Combine the state of several sensors** with type **Sum** over all Lifetime Energy sensors. It stays `unavailable` until every inverter has reported at least once, which prevents false meter resets after a restart.

> The Lifetime Energy value is the inverter's own counter (kWh + Wh/1000), so the total keeps counting correctly through restarts and outages.

---

## 📊 Available Sensors

Per inverter (device `Inverter <SERIAL>`):

| Entity | Unit | Notes |
|---|---|---|
| `sensor.enecsys_SERIAL_power` | W | DC power (name kept for backwards compatibility) |
| `sensor.enecsys_SERIAL_ac_power` | W | AC power fed into the grid |
| `sensor.enecsys_SERIAL_voltage` | V | Grid voltage |
| `sensor.enecsys_SERIAL_temperature` | °C | |
| `sensor.enecsys_SERIAL_lifetime_energy` | kWh | Counter from the inverter, restored after a restart |
| `sensor.enecsys_SERIAL_efficiency` | % | Diagnostic; only reported at 20 W DC or more |
| `sensor.enecsys_SERIAL_frequency` | Hz | Diagnostic; whole numbers only |
| `sensor.enecsys_SERIAL_status` | hex | Diagnostic; `0000` = normal |
| `sensor.enecsys_SERIAL_mode` | enum | `producing`, `standby`, `no_grid` |
| `sensor.enecsys_SERIAL_last_seen` | timestamp | Diagnostic |

System totals:

- `sensor.enecsys_total_system_power` (sum of DC power of all inverters)
- `sensor.enecsys_total_ac_power` (sum of AC power of all inverters)

### Behaviour notes

- Inverters report about every 2 minutes and stop at night. Sensors for an inverter appear when its first message arrives, so after a restart the new sensors only show up once the inverters are awake again.
- After 15 minutes of silence: Power and AC Power drop to 0, Voltage, Temperature, Efficiency, Frequency, Status and Mode become `unavailable`, Lifetime Energy and Last Seen keep their last value.
- **Mode** is derived from observed behaviour, not from a specification: 0 V grid voltage → `no_grid`; grid present but no AC output → `standby` (typical at dawn while an inverter starts up); otherwise `producing`.
- **Status** shows the two raw status bytes in hex. `0000` is normal; values such as `0405` occur during start-up or when there is no grid.
- Efficiency (AC/DC) is only meaningful at some power, because the inverters report whole watts.
- Inverters are discovered automatically; there is no list of serial numbers to maintain.

---

## 🐛 Troubleshooting

**"Sensors aren't showing up."**

- Check the Home Assistant logs. You should see `New connection from...` when the Gateway tries to connect (enable debug logging, see below).
- Ensure your firewall allows traffic on port 5040.
- At night the inverters are silent, so wait until the sun is up.

**"My log says 'Address already in use'."**

- You might have another service (like an old script or another add-on) using port 5040. Change the port in the Integration options and on the Gateway.

**"One inverter has no new sensors."**

- New sensors are created when the inverter's first message arrives. Check the log for `Decoded <SERIAL>`; if there is none, the inverter is not reporting.
- Check **Settings > Devices > Inverter <SERIAL>** for hidden or disabled entities; Efficiency, Frequency, Status and Last Seen are listed under *Diagnostic*.
- Reload the integration, and look for `Error adding entity` in the log.

**"An inverter shows Mode `no_grid`."**

- The inverter talks to the gateway over Zigbee but sees no AC voltage (0 V / 0 Hz). Check its AC connector, cable and the circuit breaker; this is not a communication problem.

**Debug logging**

```yaml
logger:
  default: info
  logs:
    custom_components.enecsys_gateway: debug
```

Every message is then logged with its raw hex. Remove it when you are done: it writes one line per message.

---

## 🔬 Message Format (reverse engineered)

Offsets are 0-based and big-endian, after base64-decoding the `WS=` payload (without the 2-character checksum at the end). This table was derived from captured data and is not an official specification.

| Bytes | Meaning |
|---|---|
| 0–3 | Inverter ID (little-endian) |
| 4–7 | Enecsys MAC prefix (`34:C6:9A`) |
| 9–11 | Gateway time counter (probably seconds since the gateway started) |
| 13 | Message class: `1` report, `2` event, `0` info (80 bytes with model text and date, not decoded) |
| 15–17 | Per-inverter report counter, restarts at wake-up |
| 18–21 | Constant (no DC voltage/current in the messages seen so far) |
| 22 | `0` running, `1` no grid, `3` standby |
| 23–24 | DC power (W) |
| 25–26 | AC power (W) |
| 27–28 | Efficiency × 0.001 (AC/DC) |
| 29 | Grid frequency (Hz, integer) |
| 30–31 | Grid voltage (V) |
| 32 | Temperature (°C) |
| 33–34 | Lifetime energy, Wh part (0–999) |
| 35–36 | Lifetime energy, kWh part |
| 37–38 | Status flags |

`WZ=` lines come from the gateway itself and carry no measurements.

## ⚠️ Known Limitations

- DC voltage and DC current are not available in the messages seen so far.
- The info message (model text and date) is received but not used.
- Tested with a Gen 1 gateway only.

---

## 🙏 Credits & License

Based on [lifeandfate1/enecsys-gateway](https://github.com/lifeandfate1/enecsys-gateway). Released under the MIT license (see `LICENSE`). Created with the help of some guy named Claude ;-)

*This is a community project and is not affiliated with Enecsys.*
