import logging
from datetime import timedelta
from typing import NamedTuple

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

DOMAIN = "enecsys_gateway"
_LOGGER = logging.getLogger(__name__)

# Inverters report about every 2 minutes and stop at night.
STALE_AFTER = timedelta(minutes=15)
CHECK_EVERY = timedelta(minutes=1)

# What a sensor does when its inverter has gone quiet.
KEEP = "keep"  # keep last value (lifetime counters, last seen)
ZERO = "zero"  # report 0 (power)
UNAVAILABLE = "unavailable"  # mark unavailable (voltage, temperature, ...)


class Spec(NamedTuple):
    name: str
    key: str
    unit: str | None
    device_class: SensorDeviceClass | None
    state_class: SensorStateClass | None
    when_stale: str
    category: EntityCategory | None = None
    restore: bool = False
    precision: int | None = None
    options: tuple | None = None


MEAS = SensorStateClass.MEASUREMENT

INVERTER_SENSORS = (
    # Existing sensors: keep names and unique ids so history is preserved.
    Spec("Power", "dc_power", UnitOfPower.WATT, SensorDeviceClass.POWER, MEAS, ZERO),
    Spec("Voltage", "ac_voltage", UnitOfElectricPotential.VOLT, SensorDeviceClass.VOLTAGE, MEAS, UNAVAILABLE),
    Spec("Temperature", "temperature", UnitOfTemperature.CELSIUS, SensorDeviceClass.TEMPERATURE, MEAS, UNAVAILABLE),
    # New sensors
    Spec("AC Power", "ac_power", UnitOfPower.WATT, SensorDeviceClass.POWER, MEAS, ZERO),
    Spec(
        "Lifetime Energy", "lifetime_energy", UnitOfEnergy.KILO_WATT_HOUR,
        SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING, KEEP,
        restore=True, precision=3,
    ),
    Spec("Efficiency", "efficiency", PERCENTAGE, None, MEAS, UNAVAILABLE, EntityCategory.DIAGNOSTIC, precision=1),
    Spec("Frequency", "frequency", UnitOfFrequency.HERTZ, SensorDeviceClass.FREQUENCY, MEAS, UNAVAILABLE, EntityCategory.DIAGNOSTIC),
    Spec("Status", "state", None, None, None, UNAVAILABLE, EntityCategory.DIAGNOSTIC),
    Spec(
        "Mode", "mode", None, SensorDeviceClass.ENUM, None, UNAVAILABLE,
        options=("producing", "standby", "no_grid"),
    ),
    Spec("Last Seen", "last_seen", None, SensorDeviceClass.TIMESTAMP, None, KEEP, EntityCategory.DIAGNOSTIC),
)


async def async_setup_entry(hass, config_entry, async_add_entities):
    """Set up sensors from a config entry."""
    known_devices = set()
    sensors = []
    totals = [
        EnecsysTotalSensor("Enecsys Total System Power", "enecsys_total_system_power", "dc_power"),
        EnecsysTotalSensor("Enecsys Total AC Power", "enecsys_total_ac_power", "ac_power"),
    ]
    async_add_entities(totals)

    @callback
    def handle_update(data):
        now = dt_util.utcnow()
        data = {**data, "last_seen": now}
        device_id = data["device_id"]

        for total in totals:
            total.update_inverter(device_id, data[total.key], now)

        if device_id not in known_devices:
            _LOGGER.info("New Inverter Detected: %s", device_id)
            known_devices.add(device_id)
            new_sensors = [EnecsysSensor(device_id, spec, data, now) for spec in INVERTER_SENSORS]
            sensors.extend(new_sensors)
            async_add_entities(new_sensors)

    @callback
    def check_stale(now):
        for entity in (*totals, *sensors):
            entity.check_stale(now)

    config_entry.async_on_unload(
        async_dispatcher_connect(hass, f"{DOMAIN}_update", handle_update)
    )
    config_entry.async_on_unload(
        async_track_time_interval(hass, check_stale, CHECK_EVERY)
    )


class EnecsysTotalSensor(SensorEntity):
    """Sums one value over all inverters that reported recently."""

    _attr_should_poll = False

    def __init__(self, name, unique_id, key):
        self.key = key
        self._attr_name = name
        self._attr_unique_id = unique_id
        self._attr_native_unit_of_measurement = UnitOfPower.WATT
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_native_value = 0
        self._seen = {}  # device_id -> (value, time of last message)

    @callback
    def update_inverter(self, device_id, value, now):
        self._seen[device_id] = (value, now)
        self._recompute(now)

    @callback
    def check_stale(self, now):
        self._recompute(now)

    def _recompute(self, now):
        total = sum(v for v, seen in self._seen.values() if now - seen <= STALE_AFTER)
        if total == self._attr_native_value:
            return
        self._attr_native_value = total
        if self.hass is not None:
            self.async_write_ha_state()


class EnecsysSensor(RestoreSensor):
    """One value of one inverter."""

    _attr_should_poll = False

    def __init__(self, device_id, spec, data, now):
        self._device_id = device_id
        self._spec = spec
        self._attr_name = f"Enecsys {device_id} {spec.name}"
        self._attr_unique_id = f"enecsys_{device_id}_{spec.key}"
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_device_class = spec.device_class
        self._attr_state_class = spec.state_class
        self._attr_entity_category = spec.category
        if spec.precision is not None:
            self._attr_suggested_display_precision = spec.precision
        if spec.options:
            self._attr_options = list(spec.options)
        self._stale = False
        self._last_seen = now
        self._attr_native_value = data.get(spec.key)

    @property
    def available(self):
        return not (self._stale and self._spec.when_stale == UNAVAILABLE)

    @property
    def device_info(self) -> DeviceInfo:
        """Group all entities of one inverter in one device."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=f"Inverter {self._device_id}",
            manufacturer="Enecsys",
            model="Micro Inverter Gen 1",
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        if self._spec.restore and self._attr_native_value is None:
            last = await self.async_get_last_sensor_data()
            if last is not None and last.native_value is not None:
                self._attr_native_value = last.native_value
        self.async_on_remove(
            async_dispatcher_connect(self.hass, f"{DOMAIN}_update", self._update_state)
        )

    @callback
    def _update_state(self, data):
        if data["device_id"] != self._device_id:
            return
        self._last_seen = dt_util.utcnow()
        self._stale = False
        data = {**data, "last_seen": self._last_seen}
        if self._spec.key in data:
            self._attr_native_value = data[self._spec.key]
        self.async_write_ha_state()

    @callback
    def check_stale(self, now):
        if self.hass is None or self._spec.when_stale == KEEP:
            return
        stale = now - self._last_seen > STALE_AFTER
        if stale == self._stale:
            return
        self._stale = stale
        if stale and self._spec.when_stale == ZERO:
            self._attr_native_value = 0
        self.async_write_ha_state()
