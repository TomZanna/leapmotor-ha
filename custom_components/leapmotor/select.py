"""Select entities for Leapmotor charging schedules."""

from __future__ import annotations

from functools import partial
from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .charging_actions import CHARGING_SCHEDULE_ACTION
from .charging_helpers import CHARGE_MODES, DAY_PRESETS, charging_plan_mode, days_preset
from .climate_helpers import (
    CLIMATE_SCHEDULE_DAY_PRESETS,
    climate_schedule_write_kwargs,
)
from .const import DOMAIN
from .coordinator import LeapmotorDataUpdateCoordinator
from .entity_helpers import build_vehicle_display_name, vehicle_feature_supported
from .entity_migration import english_entity_slug
from .remote_helpers import async_execute_remote_action, format_remote_error

DAY_OPTIONS = tuple(DAY_PRESETS)
CLIMATE_DAY_OPTIONS = tuple(CLIMATE_SCHEDULE_DAY_PRESETS)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Leapmotor charging-schedule select entities."""
    coordinator: LeapmotorDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    for vin, vehicle_data in coordinator.data.get("vehicles", {}).items():
        vehicle = vehicle_data["vehicle"]
        entities: list[SelectEntity] = []
        if vehicle_feature_supported(vehicle, "charging_schedule_mode"):
            entities.append(LeapmotorChargingScheduleModeSelect(coordinator, vin))
        if vehicle_feature_supported(vehicle, "charging_schedule_days"):
            entities.append(LeapmotorChargingScheduleDaysSelect(coordinator, vin))
        if vehicle_data.get("climate_schedule", {}).get("available"):
            entities.append(LeapmotorClimateScheduleDaysSelect(coordinator, vin))
            entities.append(LeapmotorClimateScheduleFanSelect(coordinator, vin))
            entities.append(LeapmotorClimateScheduleModeSelect(coordinator, vin))
        if not entities:
            continue
        async_add_entities(
            entities,
            config_subentry_id=coordinator.config_subentry_id_for_vin(vin),
        )


class LeapmotorChargingScheduleModeSelect(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    SelectEntity,
):
    """One-off or recurring charging schedule mode."""

    _attr_has_entity_name = True
    _attr_translation_key = "charging_schedule_mode"
    _attr_icon = "mdi:calendar-sync"

    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._attr_unique_id = f"{vin}_charging_schedule_mode"
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("select", "charging_schedule_mode")
            or "charging_schedule_mode",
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
    def options(self) -> list[str]:
        """Return supported schedule modes."""
        return list(CHARGE_MODES)

    @property
    def current_option(self) -> str | None:
        """Return the current schedule mode."""
        return charging_plan_mode(self.vehicle_data["charging"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the raw plan fields for diagnostics."""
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
            "charging_plan_complete": charging.get("charging_plan_complete"),
            "charging_plan_missing_fields": charging.get("charging_plan_missing_fields"),
            "circulation_raw": charging.get("charging_planned_circulation"),
        }

    async def async_select_option(self, option: str) -> None:
        """Write the selected one-off or recurring mode."""
        if option not in CHARGE_MODES:
            raise HomeAssistantError(f"Unsupported charging schedule mode: {option}")
        await async_execute_remote_action(
            self.coordinator,
            self.vin,
            CHARGING_SCHEDULE_ACTION,
            {"mode": option},
        )


class LeapmotorChargingScheduleDaysSelect(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    SelectEntity,
):
    """Preset weekdays for the charging schedule."""

    _attr_has_entity_name = True
    _attr_translation_key = "charging_schedule_days"
    _attr_icon = "mdi:calendar-week"

    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._attr_unique_id = f"{vin}_charging_schedule_days"
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("select", "charging_schedule_days")
            or "charging_schedule_days",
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
    def options(self) -> list[str]:
        """Return supported day presets."""
        return list(DAY_OPTIONS)

    @property
    def current_option(self) -> str | None:
        """Return the matching preset, or None for custom days."""
        return days_preset(self.vehicle_data["charging"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the raw cycle mask for diagnostics."""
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
            "cycles_raw": charging.get("charging_planned_cycles"),
            "charging_plan_days": charging.get("charging_planned_days"),
            "charging_plan_complete": charging.get("charging_plan_complete"),
            "charging_plan_missing_fields": charging.get("charging_plan_missing_fields"),
        }

    async def async_select_option(self, option: str) -> None:
        """Write the selected weekday preset."""
        days = DAY_PRESETS.get(option)
        if days is None:
            raise HomeAssistantError(f"Unsupported charging schedule days: {option}")
        await async_execute_remote_action(
            self.coordinator,
            self.vin,
            CHARGING_SCHEDULE_ACTION,
            {"days": list(days)},
        )


class LeapmotorClimateScheduleDaysSelect(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    SelectEntity,
):
    """Weekday preset for the primary climate schedule entry."""

    _attr_has_entity_name = True
    _attr_translation_key = "climate_schedule_days"
    _attr_icon = "mdi:calendar-week"

    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._attr_unique_id = f"{vin}_climate_schedule_days"
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("select", "climate_schedule_days")
            or "climate_schedule_days",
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
    def options(self) -> list[str]:
        """Return the supported climate weekday presets."""
        return list(CLIMATE_DAY_OPTIONS)

    @property
    def current_option(self) -> str | None:
        """Return the matching preset, or None for custom days."""
        return self.climate_schedule.get("day_preset")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return schedule diagnostics."""
        schedule = self.climate_schedule
        return {
            "vin": self.vin,
            "climate_schedule_days_raw": schedule.get("days"),
            "climate_schedule_set_id": schedule.get("set_id"),
            "climate_schedule_start": schedule.get("start"),
        }

    async def async_select_option(self, option: str) -> None:
        """Write the selected weekday preset."""
        if option not in CLIMATE_SCHEDULE_DAY_PRESETS:
            raise HomeAssistantError(f"Unsupported climate schedule days: {option}")
        if not self.coordinator.operation_password_configured(self.vin):
            raise HomeAssistantError(
                "Vehicle PIN is not configured. Read-only data works without a PIN, "
                "but climate schedule changes require it."
            )
        schedule = self.climate_schedule
        start_time = schedule.get("start")
        if not start_time:
            raise HomeAssistantError(
                "Set the climate schedule start time before changing its weekdays."
            )
        write_kwargs = climate_schedule_write_kwargs(
            schedule.get("raw"),
            start_time=start_time,
            days=list(CLIMATE_SCHEDULE_DAY_PRESETS[option]),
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


class LeapmotorClimateScheduleFanSelect(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    SelectEntity,
):
    """Fan level for the primary climate schedule entry."""

    _attr_has_entity_name = True
    _attr_translation_key = "climate_schedule_fan"
    _attr_icon = "mdi:fan"

    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._attr_unique_id = f"{vin}_climate_schedule_fan"
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("select", "climate_schedule_fan")
            or "climate_schedule_fan",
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
    def options(self) -> list[str]:
        """Return the supported fan levels."""
        return [str(level) for level in range(1, 8)]

    @property
    def current_option(self) -> str | None:
        """Return the scheduled fan level."""
        value = self.climate_schedule.get("fan_speed")
        return str(value) if value is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return schedule diagnostics."""
        schedule = self.climate_schedule
        return {
            "vin": self.vin,
            "climate_schedule_set_id": schedule.get("set_id"),
            "climate_schedule_start": schedule.get("start"),
            "climate_schedule_temperature": schedule.get("temperature"),
            "climate_schedule_mode": schedule.get("mode"),
        }

    async def async_select_option(self, option: str) -> None:
        """Set the scheduled fan level only."""
        if option not in self.options:
            raise HomeAssistantError(f"Unsupported climate schedule fan level: {option}")
        if not self.coordinator.operation_password_configured(self.vin):
            raise HomeAssistantError(
                "Vehicle PIN is not configured. Read-only data works without a PIN, "
                "but climate schedule changes require it."
            )
        schedule = self.climate_schedule
        start_time = schedule.get("start")
        if not start_time:
            raise HomeAssistantError(
                "Set the climate schedule start time before changing its fan level."
            )
        write_kwargs = climate_schedule_write_kwargs(
            schedule.get("raw"),
            start_time=start_time,
            fan_speed=int(option),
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


class LeapmotorClimateScheduleModeSelect(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    SelectEntity,
):
    """Climate mode for the primary climate schedule entry."""

    _attr_has_entity_name = True
    _attr_translation_key = "climate_schedule_mode"
    _attr_icon = "mdi:hvac"

    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._attr_unique_id = f"{vin}_climate_schedule_mode"
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("select", "climate_schedule_mode")
            or "climate_schedule_mode",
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
    def options(self) -> list[str]:
        """Return the supported scheduled climate modes."""
        return ["cold", "hot", "nohotcold"]

    @property
    def current_option(self) -> str | None:
        """Return the scheduled climate mode."""
        value = self.climate_schedule.get("mode")
        return str(value) if value is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return schedule diagnostics."""
        schedule = self.climate_schedule
        return {
            "vin": self.vin,
            "climate_schedule_set_id": schedule.get("set_id"),
            "climate_schedule_start": schedule.get("start"),
            "climate_schedule_temperature": schedule.get("temperature"),
            "climate_schedule_fan_speed": schedule.get("fan_speed"),
        }

    async def async_select_option(self, option: str) -> None:
        """Set the scheduled climate mode only."""
        if option not in self.options:
            raise HomeAssistantError(f"Unsupported climate schedule mode: {option}")
        if not self.coordinator.operation_password_configured(self.vin):
            raise HomeAssistantError(
                "Vehicle PIN is not configured. Read-only data works without a PIN, "
                "but climate schedule changes require it."
            )
        schedule = self.climate_schedule
        start_time = schedule.get("start")
        if not start_time:
            raise HomeAssistantError(
                "Set the climate schedule start time before changing its mode."
            )
        write_kwargs = climate_schedule_write_kwargs(
            schedule.get("raw"),
            start_time=start_time,
            mode=option,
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
