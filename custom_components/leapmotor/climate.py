"""Climate platform for Leapmotor."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .climate_helpers import (
    FAN_MODES,
    PRESET_MODES,
    SWING_MODES,
    build_climate_request,
    fan_mode_from_values,
    hvac_mode_from_status,
    preset_mode_from_recirculation,
    swing_mode_from_air_direction,
    swing_mode_from_windshield,
    target_temperature_from_status,
)
from .const import DOMAIN
from .coordinator import LeapmotorDataUpdateCoordinator
from .entity_helpers import build_vehicle_display_name
from .entity_migration import english_entity_slug
from .remote_helpers import RemoteActionSpec, async_execute_remote_action


CLIMATE_SET_ACTION = RemoteActionSpec(
    action="set_climate",
    translation_key="set_climate",
    icon="mdi:air-conditioner",
    method_name="set_climate",
    service_name="set_climate",
)

CLIMATE_OFF_ACTION = RemoteActionSpec(
    action="ac_off",
    translation_key="climate_control",
    icon="mdi:air-conditioner",
    method_name="ac_off",
    service_name="ac_off",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Leapmotor climate entities."""
    coordinator: LeapmotorDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    for vin, vehicle_data in coordinator.data.get("vehicles", {}).items():
        diagnostics = vehicle_data.get("diagnostics", {})
        status = vehicle_data.get("status", {})
        if (
            diagnostics.get("climate_on") is None
            and status.get("climate_set_temp_left_c") is None
        ):
            continue
        async_add_entities(
            [LeapmotorClimateEntity(coordinator, vin)],
            config_subentry_id=coordinator.config_subentry_id_for_vin(vin),
        )


class LeapmotorClimateEntity(
    CoordinatorEntity[LeapmotorDataUpdateCoordinator],
    ClimateEntity,
):
    """Single-zone Leapmotor climate control."""

    _attr_has_entity_name = True
    _attr_translation_key = "climate"
    _attr_icon = "mdi:air-conditioner"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 1
    _attr_min_temp = 18
    _attr_max_temp = 32
    _attr_hvac_modes = [
        HVACMode.OFF,
        HVACMode.COOL,
        HVACMode.HEAT,
        HVACMode.FAN_ONLY,
    ]
    _attr_fan_modes = list(FAN_MODES)
    _attr_swing_modes = list(SWING_MODES)
    _attr_preset_modes = list(PRESET_MODES)
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.SWING_MODE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(
        self,
        coordinator: LeapmotorDataUpdateCoordinator,
        vin: str,
    ) -> None:
        super().__init__(coordinator)
        self.vin = vin
        self._attr_unique_id = f"{vin}_climate"
        vehicle = self.vehicle_data["vehicle"]
        self._attr_suggested_object_id = _suggested_object_id(
            vehicle,
            english_entity_slug("climate", "climate") or "climate",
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
        return super().available and self.coordinator.operation_password_configured(
            self.vin
        )

    @property
    def current_temperature(self) -> float | None:
        """Return the measured cabin temperature."""
        return _safe_float(self.vehicle_data["status"].get("interior_temp_c"))

    @property
    def target_temperature(self) -> float | None:
        """Return the configured target temperature."""
        return target_temperature_from_status(self.vehicle_data["status"])

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return the current HVAC mode."""
        diagnostics = self.vehicle_data["diagnostics"]
        mode = hvac_mode_from_status(
            climate_on=diagnostics.get("climate_on"),
            cooling_heating_mode=diagnostics.get("climate_cooling_heating_mode"),
            climate_mode=diagnostics.get("climate_mode"),
        )
        if mode is None:
            return None
        try:
            return HVACMode(mode)
        except ValueError:
            return None

    @property
    def fan_mode(self) -> str | None:
        """Return the current fan level."""
        diagnostics = self.vehicle_data["diagnostics"]
        status = self.vehicle_data["status"]
        return fan_mode_from_values(
            diagnostics.get("climate_fan_volume"),
            diagnostics.get("climate_fan_volume_setting"),
            status.get("raw_ac_fan_speed_code"),
        )

    @property
    def swing_mode(self) -> str | None:
        """Return the current air outlet position."""
        diagnostics = self.vehicle_data["diagnostics"]
        return swing_mode_from_air_direction(
            diagnostics.get("climate_air_direction")
        ) or swing_mode_from_windshield(diagnostics.get("windshield_defrosting"))

    @property
    def preset_mode(self) -> str | None:
        """Return the current air-source preset."""
        return preset_mode_from_recirculation(
            self.vehicle_data["diagnostics"].get("air_recirculation")
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return useful climate metadata and raw diagnostics."""
        vehicle = self.vehicle_data["vehicle"]
        diagnostics = self.vehicle_data["diagnostics"]
        return {
            "vin": self.vin,
            "car_id": vehicle.get("car_id"),
            "car_type": vehicle.get("car_type"),
            "is_shared": vehicle.get("is_shared"),
            "operation_password_configured": (
                self.coordinator.operation_password_configured(self.vin)
            ),
            "climate_mode": diagnostics.get("climate_mode"),
            "ac_operation_mode": diagnostics.get("ac_operation_mode"),
            "climate_cooling_heating_mode": diagnostics.get(
                "climate_cooling_heating_mode"
            ),
            "climate_air_direction": diagnostics.get("climate_air_direction"),
            "climate_air_direction_name": diagnostics.get(
                "climate_air_direction_name"
            ),
            "raw_air_position_code": diagnostics.get("climate_air_direction"),
            "raw_ac_fan_speed_code": self.vehicle_data["status"].get(
                "raw_ac_fan_speed_code"
            ),
            "windshield_defrosting": diagnostics.get("windshield_defrosting"),
            "air_recirculation": diagnostics.get("air_recirculation"),
        }

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the HVAC mode."""
        if hvac_mode == HVACMode.OFF:
            await self._async_turn_off()
            return
        if hvac_mode not in (HVACMode.COOL, HVACMode.HEAT, HVACMode.FAN_ONLY):
            raise HomeAssistantError(f"Unsupported Leapmotor HVAC mode: {hvac_mode}")
        await self._async_apply_climate(hvac_mode=hvac_mode.value)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the target temperature."""
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None:
            return
        await self._async_apply_climate(temperature=float(temperature))

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set the fan level."""
        if fan_mode not in FAN_MODES:
            raise HomeAssistantError(f"Unsupported Leapmotor fan mode: {fan_mode}")
        await self._async_apply_climate(fan_mode=fan_mode)

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        """Set the air outlet position."""
        if swing_mode not in SWING_MODES:
            raise HomeAssistantError(
                f"Unsupported Leapmotor air direction: {swing_mode}"
            )
        await self._async_apply_climate(swing_mode=swing_mode)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the air-source preset."""
        if preset_mode not in PRESET_MODES:
            raise HomeAssistantError(
                f"Unsupported Leapmotor climate preset: {preset_mode}"
            )
        await self._async_apply_climate(preset_mode=preset_mode)

    async def async_turn_on(self) -> None:
        """Turn climate control on."""
        await self._async_apply_climate()

    async def async_turn_off(self) -> None:
        """Turn climate control off."""
        await self._async_turn_off()

    async def _async_turn_off(self) -> None:
        """Send the model-aware climate-off command."""
        await async_execute_remote_action(
            self.coordinator,
            self.vin,
            CLIMATE_OFF_ACTION,
        )

    async def _async_apply_climate(
        self,
        *,
        hvac_mode: str | None = None,
        temperature: float | None = None,
        fan_mode: str | None = None,
        swing_mode: str | None = None,
        preset_mode: str | None = None,
    ) -> None:
        """Send one full climate command while preserving unspecified settings."""
        current_mode = self.hvac_mode.value if self.hvac_mode is not None else None
        request = build_climate_request(
            hvac_mode=hvac_mode or current_mode,
            temperature=(
                temperature if temperature is not None else self.target_temperature
            ),
            fan_mode=fan_mode or self.fan_mode,
            swing_mode=swing_mode or self.swing_mode,
            preset_mode=preset_mode or self.preset_mode,
            target_temperature=self.target_temperature,
        )
        # The service/API takes the position name; the raw code is for entities.
        request.pop("air_position_code", None)
        await async_execute_remote_action(
            self.coordinator,
            self.vin,
            CLIMATE_SET_ACTION,
            request,
        )


def _safe_float(raw: Any) -> float | None:
    """Return a float for backend values, or None."""
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _suggested_object_id(vehicle: dict[str, Any], slug: str) -> str:
    """Return a stable English suggested object id independent from UI language."""
    prefix = str(vehicle.get("car_type") or "leapmotor").strip().lower()
    prefix = "".join(char if char.isalnum() else "_" for char in prefix).strip("_")
    return f"{prefix or 'leapmotor'}_{slug}"

