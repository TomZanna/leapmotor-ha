"""Time entities for Leapmotor charging schedules."""

from __future__ import annotations

from datetime import time as dt_time
from functools import partial
from typing import Any

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .charging_actions import CHARGING_SCHEDULE_ACTION
from .charging_helpers import format_schedule_time, schedule_time_value
from .climate_helpers import (
    climate_schedule_time,
    climate_schedule_write_kwargs,
    format_climate_schedule_start,
)
from .const import DOMAIN
from .coordinator import LeapmotorDataUpdateCoordinator
from .entity_helpers import build_vehicle_display_name, vehicle_feature_supported
from .entity_migration import english_entity_slug
from .remote_helpers import async_execute_remote_action, format_remote_error


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Leapmotor charging-schedule time entities."""
    coordinator: LeapmotorDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    for vin, vehicle_data in coordinator.data.get("vehicles", {}).items():
        vehicle = vehicle_data["vehicle"]
        entities: list[TimeEntity] = [
            LeapmotorChargingScheduleTime(
                coordinator,
                vin,
                unique_suffix="charging_schedule_start_time",
                translation_key="charging_schedule_start_time",
                field="start",
            ),
        ]
        if vehicle_feature_supported(vehicle, "charging_schedule_end_time"):
            entities.append(
                LeapmotorChargingScheduleTime(
                    coordinator,
                    vin,
                    unique_suffix="charging_schedule_end_time",
                    translation_key="charging_schedule_end_time",
                    field="end",
                )
            )
        if vehicle_data.get("climate_schedule", {}).get("available"):
            entities.append(LeapmotorClimateScheduleStartTime(coordinator, vin))
        async_add_entities(
            entities,
            config_subentry_id=coordinator.config_subentry_id_for_vin(vin),
        )


class LeapmotorChargingScheduleTime(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    TimeEntity,
):
    """Editable start or end time for the vehicle charging schedule."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:clock-time-four-outline"

    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
        *,
        unique_suffix: str,
        translation_key: str,
        field: str,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._field = field
        self._attr_unique_id = f"{vin}_{unique_suffix}"
        self._attr_translation_key = translation_key
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("time", unique_suffix) or unique_suffix,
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
    def native_value(self) -> dt_time | None:
        """Return the configured schedule time."""
        charging = self.vehicle_data["charging"]
        if self._field == "start":
            desired = self.coordinator.charging_desired_start(self.vin)
            if desired and charging.get("charging_planned_enabled") not in (
                1,
                "1",
                True,
            ):
                return schedule_time_value(desired)
            return schedule_time_value(charging.get("charging_planned_start"))
        return schedule_time_value(charging.get("charging_planned_end"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return charging-plan metadata useful for diagnostics."""
        vehicle = self.vehicle_data["vehicle"]
        charging = self.vehicle_data["charging"]
        desired = self.coordinator.charging_desired_start(self.vin)
        return {
            "vin": self.vin,
            "car_id": vehicle.get("car_id"),
            "car_type": vehicle.get("car_type"),
            "is_shared": vehicle.get("is_shared"),
            "operation_password_configured": self.coordinator.operation_password_configured(
                self.vin
            ),
            "raw_value": (
                charging.get("charging_planned_start")
                if self._field == "start"
                else charging.get("charging_planned_end")
            ),
            "desired_start": desired,
            "effective_start": charging.get("charging_planned_start"),
            "charging_plan_enabled": charging.get("charging_planned_enabled"),
            "charging_plan_complete": charging.get("charging_plan_complete"),
            "charging_plan_missing_fields": charging.get("charging_plan_missing_fields"),
        }

    async def async_set_value(self, value: dt_time) -> None:
        """Update one schedule time while preserving the rest of the plan."""
        charging = self.vehicle_data["charging"]
        existing = (
            charging.get("charging_planned_start")
            if self._field == "start"
            else charging.get("charging_planned_end")
        )
        if self._field == "start":
            existing = self.coordinator.charging_desired_start(self.vin) or existing
        formatted = format_schedule_time(value, existing)
        if self._field == "start":
            await self.coordinator.async_set_charging_desired_start(
                self.vin, formatted
            )
            is_enabled = charging.get("charging_planned_enabled") in (
                1,
                "1",
                True,
            )
            if not is_enabled:
                # The schedule is disabled. Keep the cloud start neutralized and
                # only remember the user's desired start for re-enabling.
                self.coordinator.set_charging_schedule_override(
                    self.vin,
                    start_time=formatted,
                )
                return
        kwargs = {"start_time": formatted} if self._field == "start" else {"end_time": formatted}
        await async_execute_remote_action(
            self.coordinator,
            self.vin,
            CHARGING_SCHEDULE_ACTION,
            kwargs,
        )


class LeapmotorClimateScheduleStartTime(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    TimeEntity,
):
    """Editable start time for the primary climate schedule entry."""

    _attr_has_entity_name = True
    _attr_translation_key = "climate_schedule_start_time"
    _attr_icon = "mdi:clock-time-four-outline"

    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._attr_unique_id = f"{vin}_climate_schedule_start_time"
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("time", "climate_schedule_start_time")
            or "climate_schedule_start_time",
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
    def native_value(self) -> dt_time | None:
        """Return the start time of the primary climate schedule entry."""
        return climate_schedule_time(self.climate_schedule.get("start"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return schedule diagnostics."""
        schedule = self.climate_schedule
        return {
            "vin": self.vin,
            "climate_schedule_raw_start": schedule.get("start"),
            "climate_schedule_set_id": schedule.get("set_id"),
            "climate_schedule_days": schedule.get("days"),
            "climate_schedule_enabled": schedule.get("enabled"),
        }

    async def async_set_value(self, value: dt_time) -> None:
        """Update the primary climate schedule start time."""
        if not self.coordinator.operation_password_configured(self.vin):
            raise HomeAssistantError(
                "Vehicle PIN is not configured. Read-only data works without a PIN, "
                "but climate schedule changes require it."
            )
        schedule = self.climate_schedule
        raw_entry = schedule.get("raw") or {}
        start_time = format_climate_schedule_start(value, schedule.get("start"))
        air_position = schedule.get("air_position_code")
        if air_position is None:
            air_position = self.vehicle_data["diagnostics"].get(
                "climate_air_direction"
            )
        write_kwargs = climate_schedule_write_kwargs(
            raw_entry,
            start_time=start_time,
            enabled=True if not raw_entry else None,
            air_position=air_position,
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


def _suggested_object_id(vehicle: dict[str, Any], slug: str) -> str:
    """Return a stable English suggested object id independent from UI language."""
    prefix = str(vehicle.get("car_type") or "leapmotor").strip().lower()
    prefix = "".join(char if char.isalnum() else "_" for char in prefix).strip("_")
    return f"{prefix or 'leapmotor'}_{slug}"
