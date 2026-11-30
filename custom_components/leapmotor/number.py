"""Number entities for Leapmotor."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import Any

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .climate_helpers import climate_schedule_write_kwargs
from .coordinator import LeapmotorDataUpdateCoordinator
from .entity_helpers import build_vehicle_display_name, vehicle_feature_supported
from .entity_migration import english_entity_slug
from .model_helpers import is_t03
from .remote_helpers import format_remote_error


@dataclass(frozen=True, slots=True)
class SeatComfortNumberDescription:
    """Description for one controllable seat-comfort number."""

    unique_suffix: str
    translation_key: str
    diagnostic_key: str
    method_name: str
    action_name: str
    position: str


SEAT_COMFORT_NUMBERS: tuple[SeatComfortNumberDescription, ...] = (
    SeatComfortNumberDescription(
        unique_suffix="driver_seat_heating",
        translation_key="driver_seat_heating",
        diagnostic_key="driver_seat_heating_level",
        method_name="seat_heat",
        action_name="seat_heat",
        position="driver",
    ),
    SeatComfortNumberDescription(
        unique_suffix="passenger_seat_heating",
        translation_key="passenger_seat_heating",
        diagnostic_key="passenger_seat_heating_level",
        method_name="seat_heat",
        action_name="seat_heat",
        position="copilot",
    ),
    SeatComfortNumberDescription(
        unique_suffix="driver_seat_ventilation",
        translation_key="driver_seat_ventilation",
        diagnostic_key="driver_seat_ventilation_level",
        method_name="seat_ventilation",
        action_name="seat_ventilation",
        position="driver",
    ),
    SeatComfortNumberDescription(
        unique_suffix="passenger_seat_ventilation",
        translation_key="passenger_seat_ventilation",
        diagnostic_key="passenger_seat_ventilation_level",
        method_name="seat_ventilation",
        action_name="seat_ventilation",
        position="copilot",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Leapmotor number entities."""
    coordinator: LeapmotorDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    for vin, vehicle_data in coordinator.data.get("vehicles", {}).items():
        entities: list[NumberEntity] = [
            LeapmotorChargeLimitNumber(coordinator, vin),
        ]
        if vehicle_data.get("climate_schedule", {}).get("available"):
            entities.append(LeapmotorClimateScheduleTemperature(coordinator, vin))
        diagnostics = vehicle_data.get("diagnostics", {})
        vehicle = vehicle_data["vehicle"]
        for description in SEAT_COMFORT_NUMBERS:
            if (
                vehicle_feature_supported(vehicle, description.unique_suffix)
                and diagnostics.get(description.diagnostic_key) is not None
            ):
                entities.append(LeapmotorSeatComfortNumber(coordinator, vin, description))
        async_add_entities(
            entities,
            config_subentry_id=coordinator.config_subentry_id_for_vin(vin),
        )


class LeapmotorChargeLimitNumber(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    NumberEntity,
):
    """Editable charge limit entity."""

    _attr_has_entity_name = True
    _attr_translation_key = "charge_limit_setting"
    _attr_native_min_value = 1
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_device_class = NumberDeviceClass.BATTERY
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:battery-sync"
    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._attr_unique_id = f"{vin}_charge_limit_setting"
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("number", "charge_limit_setting") or "charge_limit_setting",
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, vin)},
            manufacturer="Leapmotor",
            model=vehicle.get("car_type"),
            name=build_vehicle_display_name(vehicle),
            serial_number=vin,
        )

    @property
    def vehicle_data(self) -> dict[str, Any]:
        """Return current data for this vehicle."""
        return self.coordinator.data["vehicles"][self.vin]

    @property
    def available(self) -> bool:
        """Return entity availability."""
        return super().available and self.coordinator.operation_password_configured(self.vin)

    @property
    def native_value(self) -> int | None:
        """Return the current charge limit."""
        value = self.vehicle_data["charging"].get("charge_limit_percent")
        if value is None:
            return None
        try:
            return int(round(float(value)))
        except (TypeError, ValueError):
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return useful vehicle metadata and charging-plan diagnostics."""
        vehicle = self.vehicle_data["vehicle"]
        charging = self.vehicle_data["charging"]
        last_write = getattr(self.coordinator.client, "last_charging_plan_write", {}) or {}
        if last_write.get("vin") != self.vin:
            last_write = {}
        t03 = is_t03(vehicle.get("car_type"))
        writable = not t03 or charging.get("is_charging") is True
        return {
            "vin": self.vin,
            "car_id": vehicle.get("car_id"),
            "car_type": vehicle.get("car_type"),
            "is_shared": vehicle.get("is_shared"),
            "operation_password_configured": self.coordinator.operation_password_configured(
                self.vin
            ),
            "charge_limit_source": charging.get("charge_limit_source"),
            "charge_limit_reliability": charging.get("charge_limit_reliability"),
            "charge_limit_writable": writable,
            "charge_limit_write_blocked_reason": (
                None
                if writable
                else "t03_requires_active_charging_session"
            ),
            "charge_limit_write_requested": charging.get("charge_limit_write_requested"),
            "charge_limit_write_readback": charging.get("charge_limit_write_readback"),
            "charge_limit_write_confirmed": charging.get("charge_limit_write_confirmed"),
            "charging_plan_complete": charging.get("charging_plan_complete"),
            "charging_plan_missing_fields": charging.get("charging_plan_missing_fields"),
            "charging_plan_source": charging.get("charging_plan_source"),
            "charging_plan_defaulted_fields": last_write.get("defaulted_fields"),
            "charging_plan_enabled_source": charging.get(
                "charging_plan_enabled_source"
            )
            or last_write.get("enabled_source"),
            "charging_plan_neutralized": last_write.get("neutralized"),
            "charging_plan_original_start": last_write.get("original_start"),
            "charging_plan_effective_start": last_write.get("effective_start"),
            "charging_plan_was_charging": last_write.get("was_charging"),
            "charge_limit_write_paused_charge": bool(
                last_write.get("was_charging") is True
                and charging.get("is_charging") is False
                and charging.get("is_plugged_in") is True
            ),
            "charging_plan_mode": charging.get("charging_planned_mode"),
            "charging_plan_cycles": charging.get("charging_planned_cycles"),
            "charging_plan_circulation": charging.get("charging_planned_circulation"),
            "charging_plan_recharge": charging.get("charging_planned_recharge"),
            "charging_schedule_capabilities": charging.get(
                "charging_schedule_capabilities"
            ),
        }

    async def async_set_native_value(self, value: float) -> None:
        """Set the charge limit."""
        if not self.coordinator.operation_password_configured(self.vin):
            raise HomeAssistantError(
                "Vehicle PIN is not configured. Read-only data works without a PIN, "
                "but charge-limit changes require it."
            )

        charge_limit_percent = int(round(value))
        vehicle = self.vehicle_data["vehicle"]
        if is_t03(vehicle.get("car_type")) and self.vehicle_data["charging"].get(
            "is_charging"
        ) is not True:
            raise HomeAssistantError(
                "On T03 the charge limit is writable only during an active "
                "charging session. Start charging and retry."
            )
        try:
            result = await self.hass.async_add_executor_job(
                self.coordinator.client.set_charge_limit,
                self.vin,
                charge_limit_percent,
            )
        except Exception as exc:
            message = format_remote_error(exc)
            self.coordinator.record_remote_action(
                self.vin,
                "set_charge_limit",
                success=False,
                error=message,
            )
            raise HomeAssistantError(message) from exc

        self.coordinator.record_remote_action(
            self.vin,
            "set_charge_limit",
            success=True,
            result=result,
        )
        self.coordinator.set_charge_limit_request(self.vin, charge_limit_percent)
        last_write = getattr(
            self.coordinator.client, "last_charging_plan_write", {}
        ) or {}
        if last_write.get("effective_enabled") == 0:
            # Keep the schedule switch off after a disabled-plan limit write,
            # even when the cloud omits the enabled flag.
            self.coordinator.set_charging_schedule_override(
                self.vin, enabled=False
            )
        await self.coordinator.async_request_refresh()
        self.coordinator.schedule_remote_followup_refresh(self.vin)


class LeapmotorClimateScheduleTemperature(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    NumberEntity,
):
    """Editable target temperature for the primary climate schedule entry."""

    _attr_has_entity_name = True
    _attr_translation_key = "climate_schedule_temperature"
    _attr_native_min_value = 18
    _attr_native_max_value = 32
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:thermometer"

    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._attr_unique_id = f"{vin}_climate_schedule_temperature"
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("number", "climate_schedule_temperature")
            or "climate_schedule_temperature",
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, vin)},
            manufacturer="Leapmotor",
            model=vehicle.get("car_type"),
            name=build_vehicle_display_name(vehicle),
            serial_number=vin,
        )

    @property
    def vehicle_data(self) -> dict[str, Any]:
        """Return current data for this vehicle."""
        return self.coordinator.data["vehicles"][self.vin]

    @property
    def climate_schedule(self) -> dict[str, Any]:
        """Return the normalized climate schedule state."""
        return self.vehicle_data.get("climate_schedule") or {}

    @property
    def available(self) -> bool:
        """Return entity availability."""
        return (
            super().available
            and self.climate_schedule.get("available") is True
            and self.coordinator.operation_password_configured(self.vin)
        )

    @property
    def native_value(self) -> int | None:
        """Return the scheduled target temperature."""
        value = self.climate_schedule.get("temperature")
        if value is None:
            return None
        try:
            return int(round(float(value)))
        except (TypeError, ValueError):
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return schedule diagnostics."""
        schedule = self.climate_schedule
        return {
            "vin": self.vin,
            "climate_schedule_set_id": schedule.get("set_id"),
            "climate_schedule_start": schedule.get("start"),
            "climate_schedule_mode": schedule.get("mode"),
            "climate_schedule_fan_speed": schedule.get("fan_speed"),
            "climate_schedule_air_position": schedule.get("air_position"),
        }

    async def async_set_native_value(self, value: float) -> None:
        """Set the scheduled target temperature only."""
        if not self.coordinator.operation_password_configured(self.vin):
            raise HomeAssistantError(
                "Vehicle PIN is not configured. Read-only data works without a PIN, "
                "but climate schedule changes require it."
            )
        schedule = self.climate_schedule
        start_time = schedule.get("start")
        if not start_time:
            raise HomeAssistantError(
                "Set the climate schedule start time before changing its temperature."
            )
        temperature = max(18, min(32, int(round(value))))
        write_kwargs = climate_schedule_write_kwargs(
            schedule.get("raw"),
            start_time=start_time,
            temperature=temperature,
        )
        try:
            result = await self.hass.async_add_executor_job(
                partial(
                    self.coordinator.client.set_climate_schedule_for_source,
                    self.vin,
                    schedule.get("source"),
                    **write_kwargs,
                )
            )
        except Exception as exc:
            message = format_remote_error(exc)
            self.coordinator.record_remote_action(
                self.vin,
                "set_climate_schedule",
                success=False,
                error=message,
            )
            raise HomeAssistantError(message) from exc
        self.coordinator.record_remote_action(
            self.vin,
            "set_climate_schedule",
            success=True,
            result=result,
        )
        await self.coordinator.async_request_refresh()
        self.coordinator.schedule_remote_followup_refresh(self.vin)


class LeapmotorSeatComfortNumber(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    NumberEntity,
):
    """Editable seat heating or ventilation level."""

    _attr_has_entity_name = True
    _attr_native_min_value = 0
    _attr_native_max_value = 3
    _attr_native_step = 1
    _attr_icon = "mdi:car-seat-heater"
    _attr_mode = "slider"

    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
        description: SeatComfortNumberDescription,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._description = description
        self._attr_translation_key = description.translation_key
        self._attr_unique_id = f"{vin}_{description.unique_suffix}"
        if "ventilation" in description.unique_suffix:
            self._attr_icon = "mdi:car-seat-cooler"
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("number", description.unique_suffix)
            or description.unique_suffix,
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, vin)},
            manufacturer="Leapmotor",
            model=vehicle.get("car_type"),
            name=build_vehicle_display_name(vehicle),
            serial_number=vin,
        )

    @property
    def vehicle_data(self) -> dict[str, Any]:
        """Return current data for this vehicle."""
        return self.coordinator.data["vehicles"][self.vin]

    @property
    def available(self) -> bool:
        """Return entity availability."""
        return super().available and self.coordinator.operation_password_configured(self.vin)

    @property
    def native_value(self) -> int | None:
        """Return current seat comfort level."""
        value = self.vehicle_data["diagnostics"].get(self._description.diagnostic_key)
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return useful vehicle metadata."""
        vehicle = self.vehicle_data["vehicle"]
        return {
            "vin": self.vin,
            "car_id": vehicle.get("car_id"),
            "car_type": vehicle.get("car_type"),
            "is_shared": vehicle.get("is_shared"),
            "operation_password_configured": self.coordinator.operation_password_configured(
                self.vin
            ),
            "seat_position": self._description.position,
        }

    async def async_set_native_value(self, value: float) -> None:
        """Set the seat comfort level."""
        if not self.coordinator.operation_password_configured(self.vin):
            raise HomeAssistantError(
                "Vehicle PIN is not configured. Read-only data works without a PIN, "
                "but seat comfort changes require it."
            )

        level = max(0, min(3, int(round(value))))
        method = getattr(self.coordinator.client, self._description.method_name)
        try:
            result = await self.hass.async_add_executor_job(
                method,
                self.vin,
                self._description.position,
                level,
            )
        except Exception as exc:
            message = format_remote_error(exc)
            self.coordinator.record_remote_action(
                self.vin,
                self._description.action_name,
                success=False,
                error=message,
            )
            raise HomeAssistantError(message) from exc

        self.coordinator.record_remote_action(
            self.vin,
            self._description.action_name,
            success=True,
            result=result,
        )
        await self.coordinator.async_request_refresh()
        self.coordinator.schedule_remote_followup_refresh(self.vin)


def _suggested_object_id(vehicle: dict[str, Any], slug: str) -> str:
    """Return a stable English suggested object id independent from UI language."""
    prefix = str(vehicle.get("car_type") or "leapmotor").strip().lower()
    prefix = "".join(char if char.isalnum() else "_" for char in prefix).strip("_")
    return f"{prefix or 'leapmotor'}_{slug}"
