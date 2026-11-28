"""Time entities for Leapmotor charging schedules."""

from __future__ import annotations

from datetime import time as dt_time
from typing import Any

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .charging_actions import CHARGING_SCHEDULE_ACTION
from .charging_helpers import format_schedule_time, schedule_time_value
from .const import DOMAIN
from .coordinator import LeapmotorDataUpdateCoordinator
from .entity_helpers import build_vehicle_display_name
from .entity_migration import english_entity_slug
from .remote_helpers import async_execute_remote_action


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Leapmotor charging-schedule time entities."""
    coordinator: LeapmotorDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    for vin in coordinator.data.get("vehicles", {}):
        async_add_entities(
            [
                LeapmotorChargingScheduleTime(
                    coordinator,
                    vin,
                    unique_suffix="charging_schedule_start_time",
                    translation_key="charging_schedule_start_time",
                    field="start",
                ),
                LeapmotorChargingScheduleTime(
                    coordinator,
                    vin,
                    unique_suffix="charging_schedule_end_time",
                    translation_key="charging_schedule_end_time",
                    field="end",
                ),
            ],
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
        raw = (
            charging.get("charging_planned_start")
            if self._field == "start"
            else charging.get("charging_planned_end")
        )
        return schedule_time_value(raw)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return charging-plan metadata useful for diagnostics."""
        vehicle = self.vehicle_data["vehicle"]
        charging = self.vehicle_data["charging"]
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
        formatted = format_schedule_time(value, existing)
        kwargs = {"start_time": formatted} if self._field == "start" else {"end_time": formatted}
        await async_execute_remote_action(
            self.coordinator,
            self.vin,
            CHARGING_SCHEDULE_ACTION,
            kwargs,
        )


def _suggested_object_id(vehicle: dict[str, Any], slug: str) -> str:
    """Return a stable English suggested object id independent from UI language."""
    prefix = str(vehicle.get("car_type") or "leapmotor").strip().lower()
    prefix = "".join(char if char.isalnum() else "_" for char in prefix).strip("_")
    return f"{prefix or 'leapmotor'}_{slug}"
