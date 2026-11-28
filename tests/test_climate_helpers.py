"""Tests for the pure Leapmotor climate helpers."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

MODULE_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "leapmotor"
    / "climate_helpers.py"
)
SPEC = importlib.util.spec_from_file_location("leapmotor_climate_helpers", MODULE_PATH)
assert SPEC and SPEC.loader
climate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = climate
SPEC.loader.exec_module(climate)


class HvacModeTests(unittest.TestCase):
    """Map the climate signals to Home Assistant HVAC modes."""

    def test_off_and_unknown(self) -> None:
        self.assertEqual(
            climate.hvac_mode_from_status(
                climate_on=False,
                cooling_heating_mode=1,
                climate_mode="fast_cool",
            ),
            climate.HVAC_OFF,
        )
        self.assertIsNone(
            climate.hvac_mode_from_status(
                climate_on=None,
                cooling_heating_mode=1,
                climate_mode="fast_cool",
            )
        )

    def test_cooling_heating_codes(self) -> None:
        expected = {
            0: climate.HVAC_FAN_ONLY,
            1: climate.HVAC_COOL,
            2: climate.HVAC_HEAT,
        }
        for code, mode in expected.items():
            with self.subTest(code=code):
                self.assertEqual(
                    climate.hvac_mode_from_status(
                        climate_on=True,
                        cooling_heating_mode=code,
                        climate_mode=None,
                    ),
                    mode,
                )

    def test_climate_mode_takes_priority(self) -> None:
        for raw, mode in (
            ("fast_cool", climate.HVAC_COOL),
            ("fast_heat", climate.HVAC_HEAT),
            ("quick_ventilation", climate.HVAC_FAN_ONLY),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(
                    climate.hvac_mode_from_status(
                        climate_on=True,
                        cooling_heating_mode=2,
                        climate_mode=raw,
                    ),
                    mode,
                )

    def test_unknown_values_do_not_invent_a_mode(self) -> None:
        self.assertIsNone(
            climate.hvac_mode_from_status(
                climate_on=True,
                cooling_heating_mode=99,
                climate_mode="off",
            )
        )


class ClimateValueTests(unittest.TestCase):
    """Cover temperature, fan, swing and preset normalization."""

    def test_target_temperature_uses_left_then_right(self) -> None:
        self.assertEqual(
            climate.target_temperature_from_status(
                {"climate_set_temp_left_c": 24, "climate_set_temp_right_c": 26}
            ),
            24,
        )
        self.assertEqual(
            climate.target_temperature_from_status(
                {"climate_set_temp_left_c": 0, "climate_set_temp_right_c": 26}
            ),
            26,
        )
        self.assertIsNone(
            climate.target_temperature_from_status({"climate_set_temp_left_c": 40})
        )

    def test_fan_mode_accepts_only_one_to_seven(self) -> None:
        self.assertEqual(climate.fan_mode_from_values(None, 4), "4")
        self.assertEqual(climate.fan_mode_from_values(0, 9, "5"), "5")
        self.assertIsNone(climate.fan_mode_from_values(None, 0, 8, "auto"))

    def test_swing_and_preset_mapping(self) -> None:
        self.assertEqual(
            climate.swing_mode_from_windshield(True), climate.SWING_WINDSHIELD
        )
        self.assertEqual(climate.swing_mode_from_windshield(False), climate.SWING_FACE)
        self.assertIsNone(climate.swing_mode_from_windshield(None))
        self.assertEqual(
            climate.preset_mode_from_recirculation(True),
            climate.PRESET_RECIRCULATION,
        )
        self.assertEqual(
            climate.preset_mode_from_recirculation(False),
            climate.PRESET_FRESH_AIR,
        )
        self.assertIsNone(climate.preset_mode_from_recirculation(None))

    def test_fallback_hvac_mode(self) -> None:
        self.assertEqual(climate.fallback_hvac_mode(climate.HVAC_HEAT, 20), "heat")
        self.assertEqual(climate.fallback_hvac_mode(climate.HVAC_OFF, 28), "heat")
        self.assertEqual(climate.fallback_hvac_mode(None, 20), "cool")
        self.assertEqual(climate.fallback_hvac_mode(None, None), "cool")

class ClimateRequestTests(unittest.TestCase):
    """Build the exact kwargs consumed by LeapmotorApiClient.set_climate."""

    def test_cool_face_fresh_air(self) -> None:
        self.assertEqual(
            climate.build_climate_request(
                hvac_mode=climate.HVAC_COOL,
                temperature=24,
                fan_mode="4",
                swing_mode=climate.SWING_FACE,
                preset_mode=climate.PRESET_FRESH_AIR,
            ),
            {
                "mode": "cold",
                "temperature": 24,
                "fan_speed": 4,
                "recirculate": False,
                "windshield_defrost": False,
                "air_direction": "face",
                "air_position": "face",
                "air_position_code": 0,
            },
        )

    def test_heat_windshield_recirculation(self) -> None:
        self.assertEqual(
            climate.build_climate_request(
                hvac_mode=climate.HVAC_HEAT,
                temperature=26,
                fan_mode="7",
                swing_mode=climate.SWING_WINDSHIELD,
                preset_mode=climate.PRESET_RECIRCULATION,
            ),
            {
                "mode": "hot",
                "temperature": 26,
                "fan_speed": 7,
                "recirculate": True,
                "windshield_defrost": True,
                "air_direction": "windshield",
                "air_position": "windshield",
                "air_position_code": 4,
            },
        )

    def test_air_position_codes_round_trip(self) -> None:
        expected = {
            "face": 0,
            "face_feet": 1,
            "feet": 2,
            "windshield_feet": 3,
            "windshield": 4,
        }
        for name, code in expected.items():
            with self.subTest(name=name):
                self.assertEqual(climate.air_position_code(name), code)
                self.assertEqual(climate.air_position_code(str(code)), code)
                self.assertEqual(climate.air_position_name(code), name)
                self.assertEqual(climate.swing_mode_from_air_direction(code), name)
        self.assertIsNone(climate.air_position_code(5))
        self.assertIsNone(climate.air_position_name("unsupported"))

    def test_vent_mode_uses_nohotcold(self) -> None:
        request = climate.build_climate_request(
            hvac_mode=climate.HVAC_FAN_ONLY,
            temperature=26,
            fan_mode="3",
            swing_mode=climate.SWING_FACE,
            preset_mode=climate.PRESET_FRESH_AIR,
        )
        self.assertEqual(request["mode"], "nohotcold")

    def test_values_are_clamped_and_defaulted(self) -> None:
        request = climate.build_climate_request(
            hvac_mode=climate.HVAC_COOL,
            temperature=10,
            fan_mode="9",
            swing_mode="unsupported",
            preset_mode="unsupported",
        )
        self.assertEqual(request["temperature"], 18)
        self.assertEqual(request["fan_speed"], 3)
        self.assertEqual(request["air_direction"], "face")
        self.assertFalse(request["recirculate"])

        request = climate.build_climate_request(
            hvac_mode=climate.HVAC_COOL,
            temperature=40,
            fan_mode=None,
            swing_mode=None,
            preset_mode=None,
        )
        self.assertEqual(request["temperature"], 32)

    def test_missing_mode_uses_target_temperature(self) -> None:
        request = climate.build_climate_request(
            hvac_mode=None,
            temperature=None,
            fan_mode=None,
            swing_mode=None,
            preset_mode=None,
            target_temperature=28,
        )
        self.assertEqual(request["mode"], "hot")
        self.assertEqual(request["temperature"], 28)


if __name__ == "__main__":
    unittest.main()

