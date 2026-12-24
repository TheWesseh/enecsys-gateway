import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .protocol import decode_ws

DOMAIN = "enecsys_gateway"
PLATFORMS = ["sensor"]
_LOGGER = logging.getLogger(__name__)

KEEP_ALIVE_RESPONSE = b"0E0000000000cgAD83\r"
MAX_BUFFER = 8192


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})
    port = entry.options.get("port", entry.data.get("port", 5040))

    @callback_safe
    def handle_line(line: str) -> None:
        if not line:
            return
        if "WS=" in line:
            payload = decode_ws(line)
            if payload is None:
                _LOGGER.debug("Ignoring undecodable WS line: %s", line)
                return
            _LOGGER.debug(
                "Decoded %s | DC %sW | AC %sW | %sV | %sC | %s kWh | state %s | raw %s",
                payload["device_id"],
                payload["dc_power"],
                payload["ac_power"],
                payload["ac_voltage"],
                payload["temperature"],
                payload["lifetime_energy"],
                payload["state"],
                payload["raw"],
            )
            async_dispatcher_send(hass, f"{DOMAIN}_update", payload)
        else:
            # e.g. WZ= messages from the gateway itself
            _LOGGER.debug("Gateway message: %s", line)

    async def handle_connection(reader, writer):
        addr = writer.get_extra_info("peername")
        _LOGGER.debug("New connection from %s", addr)
        try:
            writer.write(KEEP_ALIVE_RESPONSE)
            await writer.drain()
        except Exception as e:
            _LOGGER.debug("Failed to send Keep-Alive: %s", e)
            return

        buffer = b""
        try:
            while True:
                chunk = await reader.read(1024)
                if not chunk:
                    break
                buffer += chunk
                # Messages end with \r; a message can be split over reads.
                while b"\r" in buffer:
                    raw, buffer = buffer.split(b"\r", 1)
                    handle_line(raw.decode("ascii", errors="ignore").strip())
                if len(buffer) > MAX_BUFFER:
                    buffer = b""
        except Exception as e:
            _LOGGER.debug("Connection error: %s", e)
        finally:
            writer.close()

    try:
        # start_server() already starts serving; serve_forever() is not needed.
        server = await asyncio.start_server(handle_connection, "0.0.0.0", port)
    except OSError as err:
        raise ConfigEntryNotReady(f"Cannot listen on port {port}: {err}") from err

    _LOGGER.info("Enecsys Server listening on port %s", port)
    hass.data[DOMAIN][entry.entry_id] = server

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(update_listener))
    return True


def callback_safe(func):
    """Never let a decoding problem kill the connection loop."""

    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            _LOGGER.debug("Packet handling failed: %s", e)

    return wrapper


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if entry.entry_id in hass.data[DOMAIN]:
        server = hass.data[DOMAIN][entry.entry_id]
        server.close()
        await server.wait_closed()
        hass.data[DOMAIN].pop(entry.entry_id)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def update_listener(hass: HomeAssistant, entry: ConfigEntry):
    await hass.config_entries.async_reload(entry.entry_id)
