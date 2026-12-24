"""Decoder for the Enecsys Gen 1 gateway 'WS=' (inverter status) messages.

Layout of the decoded message (0-based offsets, big-endian), derived from
captured gateway data:

     0-3   inverter id (little-endian)
     4-8   constant (network / gateway address)
     9-11  gateway time counter (probably seconds)
    13     message class: 1 = regular report, 2 = event report (own counter),
           0 = info message (80 bytes, ASCII type + date; not decoded here)
    15-17  per-inverter report counter (+1 per ~2 min, restarts at wake-up)
    18-22  18-21 constant; 22 = 0 running, 1 = no grid, 3 = standby (observed)
    23-24  DC power (W)
    25-26  AC power (W)
    27-28  efficiency (AC/DC) x 0.001
    29     grid frequency (Hz, integer)
    30-31  grid voltage (V)
    32     temperature (deg C)
    33-34  lifetime energy, Wh part (0-999)
    35-36  lifetime energy, kWh part
    37-38  status flags (0000 = normal; 0405, 0401, 0001, 4401 seen at start-up)

The two trailing characters of a WS line are a checksum, not base64.
"""
from __future__ import annotations

import base64
import binascii
from typing import Any

MIN_LENGTH = 39
# Efficiency is AC/DC with whole watts, so it is meaningless at tiny power.
MIN_POWER_FOR_EFFICIENCY = 20


def decode_ws(line: str) -> dict[str, Any] | None:
    """Decode one 'WS=...' line. Returns None if it is not usable."""
    if "WS=" not in line:
        return None

    payload = line.split("WS=", 1)[1].strip()
    if "=" in payload:
        # Padded base64: the checksum follows the padding.
        payload = payload.split("=", 1)[0]
    else:
        payload = payload[:-2]  # strip the 2-character checksum

    payload = payload.replace("-", "+").replace("_", "/")
    payload += "=" * (-len(payload) % 4)

    try:
        buf = base64.b64decode(payload)
    except (binascii.Error, ValueError):
        return None
    if len(buf) < MIN_LENGTH:
        return None
    # Only class 1 (report) and 2 (event) carry measurements.
    if buf[13] not in (1, 2):
        return None

    def word(start: int, end: int) -> int:
        return int.from_bytes(buf[start:end], "big")

    dc_power = word(23, 25)
    ac_voltage = word(30, 32)
    temperature = buf[32]

    # 0 V is valid (inverter sees no grid); only reject obvious garbage.
    if ac_voltage > 300 or temperature > 120:
        return None

    efficiency = None
    if dc_power >= MIN_POWER_FOR_EFFICIENCY:
        efficiency = round(word(27, 29) * 0.1, 1)  # x0.001 ratio -> percent

    ac_power = word(25, 27)
    state = word(37, 39)
    # Derived from observed behaviour, not from a protocol specification.
    if ac_voltage == 0:
        mode = "no_grid"
    elif ac_power == 0:
        mode = "standby"
    else:
        mode = "producing"

    return {
        "device_id": buf[0:4][::-1].hex().upper(),
        "message_class": buf[13],
        "mode": mode,
        "gateway_counter": word(9, 12),
        "sequence": word(15, 18),
        "dc_power": dc_power,
        "ac_power": ac_power,
        "efficiency": efficiency,
        "frequency": buf[29],
        "ac_voltage": ac_voltage,
        "temperature": temperature,
        "lifetime_energy": round(word(35, 37) + word(33, 35) / 1000, 3),
        "state": f"{state:04X}",
        "raw": buf[:MIN_LENGTH].hex(),
    }
