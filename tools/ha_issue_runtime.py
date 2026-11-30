"""Offline HA regressions for diagnostics, entity defaults and service boundaries.

Run separately from unit tests: python tools/ha_issue_runtime.py -v
CI runs it against homeassistant 2025.3.0 (minimum) and the latest release;
all vehicle data is synthetic.
"""
import asyncio
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch

from homeassistant import auth, config_entries, loader
from homeassistant.core import HomeAssistant
import voluptuous as vol
from homeassistant.helpers import area_registry, device_registry, entity_registry, frame
from homeassistant.setup import async_setup_component

ROOT = Path(__file__).resolve().parents[1]
VIN = "SYNTHETIC-VIN-123456"


class IssueRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="leapmotor-issues-")
        self.addCleanup(self.directory.cleanup)
        target = Path(self.directory.name) / "custom_components" / "leapmotor"
        shutil.copytree(ROOT / "custom_components/leapmotor", target,
                        ignore=shutil.ignore_patterns("__pycache__"))
        package = types.ModuleType("custom_components")
        package.__path__ = [str(target.parent)]
        for name in list(sys.modules):
            if name == "custom_components" or name.startswith("custom_components."):
                del sys.modules[name]
        sys.modules["custom_components"] = package
        self.hass = HomeAssistant(self.directory.name)
        self.hass.config.skip_pip = True
        loader.async_setup(self.hass)
        self.hass.config_entries = config_entries.ConfigEntries(self.hass, {})
        await self.hass.config_entries.async_initialize()
        # Newer Home Assistant releases set these helpers up before loading registries.
        for helper in (frame, device_registry):
            if hasattr(helper, "async_setup"):
                helper.async_setup(self.hass)
        await asyncio.gather(area_registry.async_load(self.hass),
                             device_registry.async_load(self.hass),
                             entity_registry.async_load(self.hass))
        self.hass.auth = await auth.auth_manager_from_config(self.hass, [], [])
        await async_setup_component(self.hass, "persistent_notification", {})
        # No cloud/network access is needed by this regression suite.
        self.network = patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access"))
        self.network.start()
        self.addCleanup(self.network.stop)
        from custom_components.leapmotor import api
        self.api = api
        self.client = api.LeapmotorApiClient(username="synthetic", password="synthetic")
        self.addCleanup(self.client.close)
        self.client._remote_control_raw = Mock(return_value={"code": 0})
        self.client._find_vehicle_by_vin = Mock(return_value=api.Vehicle(VIN, None, "T03", "Private Owner", False))
        self.client.get_vehicle_status = Mock()
        self.client.last_api_results = {"remote_control": {"remote_ctl_id": "private-remote-session"}}
        self.client.user_id = "private-user-123456"
        self.client.fetch_data = Mock()
        self.factory = patch("custom_components.leapmotor.LeapmotorApiClient", return_value=self.client)
        self.factory.start()
        self.addCleanup(self.factory.stop)

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)

    async def load_entry(self, model="T03", plan=None, charge_plan=None,
                         climate_schedule=None):
        vehicle = self.api.Vehicle(VIN, "private-car-123456", model, "Private Owner", False)
        self.client._find_vehicle_by_vin.return_value = vehicle
        status_data = {
            "signal": {"1204": 75, "1939": 0, **({"1816": 0} if model == "A10" else {})},
            "ptcState": 2,
            "chargesocSetting": 95,
            "chargeTimeSetting": "00:00",
        }
        if plan is not None:
            status_data["config"] = {"3": plan}
        result = self.api.normalize_vehicle(
            vehicle,
            {"data": status_data},
            None,
            charge_plan_json=charge_plan,
            climate_schedule_json=climate_schedule,
        )
        result["diagnostics"].update(
            available_energy_kwh=36.13,
            climate_air_direction=0,
            climate_on=True,
            climate_mode="fast_cool",
            climate_cooling_heating_mode=1,
            climate_fan_volume=4,
            air_recirculation=True,
            windshield_defrosting=False,
        )
        result["status"]["climate_set_temp_left_c"] = 24
        self.client.fetch_data.return_value = {"vehicles": {VIN: result}}
        entry = config_entries.ConfigEntry(
            domain="leapmotor", title="Private Account Title", version=1, minor_version=1,
            data={"username": "synthetic", "password": "private-password", "device_id": "synthetic",
                  "operation_password": "1234"}, options={}, unique_id="synthetic",
            source="user", discovery_keys=types.MappingProxyType({}), subentries_data=None,
        )
        await self.hass.config_entries.async_add(entry)
        await self.hass.async_block_till_done()
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        return entry

    def assert_private_values_absent(self, result):
        encoded = json.dumps(result)
        for value in (VIN, "Private Owner", "Private Account Title", "private-remote-session",
                      "private-password", "private-car-123456", "private-user-123456"):
            self.assertNotIn(value, encoded)
        self.assertIn("***123456", encoded)

    async def test_both_diagnostics_exports_redact_nested_values_without_mutation(self):
        entry = await self.load_entry()
        from custom_components.leapmotor.diagnostics import async_get_config_entry_diagnostics
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        nested = {"items": [{"VIN": VIN, "nickname": "Private Owner",
                             "remoteCtlId": "private-remote-session"}]}
        coordinator.data["vehicles"][VIN]["history"]["nested"] = nested
        coordinator.client.last_api_results["nested"] = nested
        before = deepcopy(coordinator.data)
        result = await async_get_config_entry_diagnostics(self.hass, entry)
        self.assert_private_values_absent(result)
        self.assertEqual(result["entry"]["vehicle_subentries"][0]["title"], "**REDACTED**")
        self.assertEqual(result["entry"]["vehicle_subentries"][0]["data"]["vin"], "***123456")
        await self.hass.services.async_call("leapmotor", "export_diagnostics",
                                          {"filename": "issue-regression.json"}, blocking=True)
        exported = json.loads((Path(self.directory.name) / "leapmotor/issue-regression.json").read_text())
        self.assert_private_values_absent(exported)
        self.assertEqual(coordinator.data, before)

    async def test_t03_charge_controls_available_through_services(self):
        entry = await self.load_entry()
        self.client.get_vehicle_status.return_value = {"data": {
            "config": {"3": {
                "isEnable": 1, "percent": 95, "beginTime": "00:00",
                "endTime": "06:00", "cycles": "1,2,3,4,5,6,7"}},
            "signal": {"1149": 2},
        }}
        self.client.get_charge_schedule = Mock(return_value={})
        self.client._remote_control_raw.reset_mock()
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        coordinator.schedule_remote_followup_refresh = Mock()
        registry = entity_registry.async_get(self.hass)
        limit_id = registry.async_get_entity_id(
            "number", "leapmotor", f"{VIN}_charge_limit_setting")
        schedule_id = registry.async_get_entity_id(
            "switch", "leapmotor", f"{VIN}_charging_schedule")
        self.assertIsNotNone(limit_id)
        self.assertIsNotNone(schedule_id)
        self.assertEqual(self.hass.states.get(limit_id).state, "95")
        await self.hass.services.async_call(
            "leapmotor", "set_charge_limit",
            {"vin": VIN, "charge_limit_percent": 80}, blocking=True)
        self.client._remote_control_raw.assert_called_once()
        self.assertEqual(self.client._remote_control_raw.call_args.kwargs["cmd_id"], "190")

    async def test_t03_disabled_plan_limit_write_neutralizes_start(self):
        entry = await self.load_entry()
        self.client.get_vehicle_status.return_value = {
            "data": {"signal": {"1149": 2}}
        }
        self.client.get_charge_schedule = Mock(return_value={
            "chargeEnable": 0,
            "chargesoc": 100,
            "circulation": 0,
            "starttime": "20:16",
        })
        self.client._remote_control_raw.reset_mock()
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        coordinator.schedule_remote_followup_refresh = Mock()
        with patch(
            "custom_components.leapmotor.api._charging_now",
            return_value=datetime(2026, 12, 1, 15, 30),
        ):
            await self.hass.services.async_call(
                "leapmotor", "set_charge_limit",
                {"vin": VIN, "charge_limit_percent": 80}, blocking=True,
            )
        payload = json.loads(
            self.client._remote_control_raw.call_args.kwargs["cmd_content"]
        )
        self.assertEqual(
            (payload["chargeEnable"], payload["chargesoc"], payload["starttime"]),
            (0, 80, "15:29"),
        )
        last_write = self.client.last_charging_plan_write
        self.assertTrue(last_write["neutralized"])
        self.assertTrue(last_write["was_charging"])
        registry = entity_registry.async_get(self.hass)
        switch_id = registry.async_get_entity_id(
            "switch", "leapmotor", f"{VIN}_charging_schedule"
        )
        self.assertEqual(self.hass.states.get(switch_id).state, "off")

    async def test_t03_desired_start_is_kept_while_plan_is_disabled(self):
        entry = await self.load_entry()
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        coordinator.schedule_remote_followup_refresh = Mock()
        self.client._remote_control_raw.reset_mock()
        registry = entity_registry.async_get(self.hass)
        time_id = registry.async_get_entity_id(
            "time", "leapmotor", f"{VIN}_charging_schedule_start_time"
        )
        await self.hass.services.async_call(
            "time", "set_value", {"entity_id": time_id, "time": "07:30:00"},
            blocking=True,
        )
        self.client._remote_control_raw.assert_not_called()
        self.assertEqual(coordinator.charging_desired_start(VIN), "07:30")
        self.assertEqual(self.hass.states.get(time_id).state, "07:30:00")

    async def test_re_enable_uses_remembered_desired_start(self):
        entry = await self.load_entry(charge_plan={
            "chargeEnable": 0,
            "chargesoc": 100,
            "circulation": 0,
            "starttime": "20:16",
        })
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        coordinator.schedule_remote_followup_refresh = Mock()
        self.client.get_vehicle_status.return_value = {"data": {"signal": {}}}
        self.client.get_charge_schedule = Mock(return_value={
            "chargeEnable": 0,
            "chargesoc": 100,
            "circulation": 0,
            "starttime": "20:16",
        })
        await coordinator.async_set_charging_desired_start(VIN, "07:30")
        self.client._remote_control_raw.reset_mock()
        registry = entity_registry.async_get(self.hass)
        switch_id = registry.async_get_entity_id(
            "switch", "leapmotor", f"{VIN}_charging_schedule"
        )
        await self.hass.services.async_call(
            "switch", "turn_on", {"entity_id": switch_id}, blocking=True
        )
        payload = json.loads(
            self.client._remote_control_raw.call_args.kwargs["cmd_content"]
        )
        self.assertEqual(
            (payload["chargeEnable"], payload["starttime"]),
            (1, "07:30"),
        )
        self.assertEqual(self.hass.states.get(switch_id).state, "on")

    async def test_disable_remembers_the_cloud_start(self):
        entry = await self.load_entry(charge_plan={
            "chargeEnable": 1,
            "chargesoc": 100,
            "circulation": 0,
            "starttime": "20:16",
        })
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        coordinator.schedule_remote_followup_refresh = Mock()
        self.client.get_vehicle_status.return_value = {"data": {"signal": {}}}
        self.client.get_charge_schedule = Mock(return_value={
            "chargeEnable": 1,
            "chargesoc": 100,
            "circulation": 0,
            "starttime": "20:16",
        })
        self.client._remote_control_raw.reset_mock()
        registry = entity_registry.async_get(self.hass)
        switch_id = registry.async_get_entity_id(
            "switch", "leapmotor", f"{VIN}_charging_schedule"
        )
        time_id = registry.async_get_entity_id(
            "time", "leapmotor", f"{VIN}_charging_schedule_start_time"
        )
        with patch(
            "custom_components.leapmotor.api._charging_now",
            return_value=datetime(2026, 12, 1, 15, 30),
        ):
            await self.hass.services.async_call(
                "switch", "turn_off", {"entity_id": switch_id}, blocking=True
            )
        payload = json.loads(
            self.client._remote_control_raw.call_args.kwargs["cmd_content"]
        )
        self.assertEqual(
            (payload["chargeEnable"], payload["starttime"]),
            (0, "15:29"),
        )
        self.assertEqual(coordinator.charging_desired_start(VIN), "20:16")
        self.assertEqual(self.hass.states.get(time_id).state, "20:16:00")

    async def test_charging_controls_exist_and_call_their_commands(self):
        entry = await self.load_entry()
        registry = entity_registry.async_get(self.hass)
        for domain, suffix in (
            ("switch", "charging"),
            ("switch", "charging_schedule"),
            ("switch", "healthy_charging"),
            ("time", "charging_schedule_start_time"),
            ("binary_sensor", "charging_plan_complete"),
        ):
            with self.subTest(domain=domain, suffix=suffix):
                self.assertIsNotNone(
                    registry.async_get_entity_id(domain, "leapmotor", f"{VIN}_{suffix}")
                )
        for domain, suffix in (
            ("time", "charging_schedule_end_time"),
            ("select", "charging_schedule_mode"),
            ("select", "charging_schedule_days"),
            ("binary_sensor", "charging_planned_weekly"),
        ):
            with self.subTest(domain=domain, suffix=suffix):
                self.assertIsNone(
                    registry.async_get_entity_id(domain, "leapmotor", f"{VIN}_{suffix}")
                )

        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        coordinator.schedule_remote_followup_refresh = Mock()
        charging_id = registry.async_get_entity_id("switch", "leapmotor", f"{VIN}_charging")
        healthy_id = registry.async_get_entity_id("switch", "leapmotor", f"{VIN}_healthy_charging")
        self.client.start_charging = Mock(return_value={"code": 0})
        self.client.set_healthy_charging = Mock(return_value={"code": 0})
        self.client.set_charging_schedule = Mock(return_value={"code": 0})
        await self.hass.services.async_call(
            "switch", "turn_on", {"entity_id": charging_id}, blocking=True
        )
        self.client.start_charging.assert_called_once_with(VIN)
        coordinator._last_remote_results.clear()
        await self.hass.services.async_call(
            "switch", "turn_on", {"entity_id": healthy_id}, blocking=True
        )
        self.client.set_healthy_charging.assert_called_once_with(VIN, enabled=True)
        coordinator._last_remote_results.clear()
        await self.hass.services.async_call(
            "leapmotor", "set_charging_schedule",
            {"vin": VIN, "start_time": "07:30"},
            blocking=True,
        )
        self.client.set_charging_schedule.assert_called_once_with(
            VIN, start_time="07:30"
        )

    async def test_charging_plan_state_reaches_native_entities(self):
        plan = {
            "isEnable": 1,
            "percent": 80,
            "beginTime": "23:00",
            "endTime": "07:00",
            "cycles": "1,1,1,1,1,0,0",
            "circulation": 1,
            "recharge": 0,
        }
        await self.load_entry("B10", plan=plan)

        registry = entity_registry.async_get(self.hass)
        expected = {
            ("time", "charging_schedule_start_time"): "23:00:00",
            ("time", "charging_schedule_end_time"): "07:00:00",
            ("select", "charging_schedule_mode"): "repeat",
            ("select", "charging_schedule_days"): "weekdays",
            ("binary_sensor", "charging_plan_complete"): "on",
            ("sensor", "charging_planned_cycles"): "1,1,1,1,1,0,0",
        }
        for (domain, suffix), state_value in expected.items():
            entity_id = registry.async_get_entity_id(
                domain, "leapmotor", f"{VIN}_{suffix}"
            )
            self.assertIsNotNone(entity_id)
            self.assertEqual(self.hass.states.get(entity_id).state, state_value)

    async def test_t03_climate_schedule_entities_from_appointment(self):
        entry = await self.load_entry(
            climate_schedule=[
                {
                    "set_id": "abc",
                    "on": "1",
                    "start_time": "2026-12-01 07:30:00",
                    "days": [1, 2, 3, 4, 5],
                    "mode": "cold",
                    "operate": "manual",
                    "temperature": "22",
                    "windlevel": "4",
                    "circle": "out",
                    "wshld": "3",
                }
            ]
        )
        registry = entity_registry.async_get(self.hass)
        expected = {
            ("switch", "climate_schedule"): "on",
            ("time", "climate_schedule_start_time"): "07:30:00",
            ("select", "climate_schedule_days"): "weekdays",
            ("number", "climate_schedule_temperature"): "22",
            ("select", "climate_schedule_fan"): "4",
            ("select", "climate_schedule_mode"): "cold",
        }
        for (domain, suffix), state_value in expected.items():
            entity_id = registry.async_get_entity_id(
                domain, "leapmotor", f"{VIN}_{suffix}"
            )
            self.assertIsNotNone(entity_id)
            self.assertEqual(self.hass.states.get(entity_id).state, state_value)

        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        coordinator.schedule_remote_followup_refresh = Mock()
        self.client.set_climate_schedule_for_source = Mock(return_value={"code": 0})
        time_id = registry.async_get_entity_id(
            "time", "leapmotor", f"{VIN}_climate_schedule_start_time"
        )
        await self.hass.services.async_call(
            "time", "set_value", {"entity_id": time_id, "time": "08:15:00"},
            blocking=True,
        )
        self.client.set_climate_schedule_for_source.assert_called_once()
        self.assertEqual(
            self.client.set_climate_schedule_for_source.call_args.args[1],
            "appointment_171",
        )
        kwargs = self.client.set_climate_schedule_for_source.call_args.kwargs
        self.assertEqual(kwargs["start_time"], "2026-12-01 08:15:00")
        self.assertEqual(kwargs["set_id"], "abc")
        self.assertEqual(kwargs["days"], [1, 2, 3, 4, 5])
        self.assertEqual(kwargs["air_position"], 3)

        self.client.set_climate_schedule_for_source.reset_mock()
        temp_id = registry.async_get_entity_id(
            "number", "leapmotor", f"{VIN}_climate_schedule_temperature"
        )
        await self.hass.services.async_call(
            "number", "set_value", {"entity_id": temp_id, "value": 26},
            blocking=True,
        )
        temp_kwargs = self.client.set_climate_schedule_for_source.call_args.kwargs
        self.assertEqual(temp_kwargs["temperature"], 26)
        self.assertEqual(temp_kwargs["start_time"], "2026-12-01 07:30:00")

        self.client.set_climate_schedule_for_source.reset_mock()
        fan_id = registry.async_get_entity_id(
            "select", "leapmotor", f"{VIN}_climate_schedule_fan"
        )
        await self.hass.services.async_call(
            "select", "select_option", {"entity_id": fan_id, "option": "6"},
            blocking=True,
        )
        fan_kwargs = self.client.set_climate_schedule_for_source.call_args.kwargs
        self.assertEqual(fan_kwargs["fan_speed"], 6)
        self.assertEqual(fan_kwargs["temperature"], 22)

        self.client.set_climate_schedule_for_source.reset_mock()
        mode_id = registry.async_get_entity_id(
            "select", "leapmotor", f"{VIN}_climate_schedule_mode"
        )
        await self.hass.services.async_call(
            "select", "select_option", {"entity_id": mode_id, "option": "hot"},
            blocking=True,
        )
        mode_kwargs = self.client.set_climate_schedule_for_source.call_args.kwargs
        self.assertEqual(mode_kwargs["mode"], "hot")
        self.assertEqual(mode_kwargs["fan_speed"], 4)

    async def test_t03_climate_schedule_entities_hidden_without_support(self):
        await self.load_entry()
        registry = entity_registry.async_get(self.hass)
        for domain, suffix in (
            ("switch", "climate_schedule"),
            ("time", "climate_schedule_start_time"),
            ("select", "climate_schedule_days"),
            ("select", "climate_schedule_fan"),
            ("select", "climate_schedule_mode"),
            ("number", "climate_schedule_temperature"),
        ):
            with self.subTest(domain=domain, suffix=suffix):
                self.assertIsNone(
                    registry.async_get_entity_id(domain, "leapmotor", f"{VIN}_{suffix}")
                )

    async def test_climate_entity_reflects_state_and_air_direction(self):
        entry = await self.load_entry()
        registry = entity_registry.async_get(self.hass)
        climate_id = registry.async_get_entity_id(
            "climate", "leapmotor", f"{VIN}_climate")
        self.assertIsNotNone(climate_id)
        state = self.hass.states.get(climate_id)
        self.assertEqual(state.state, "cool")
        self.assertEqual(state.attributes["temperature"], 24)
        self.assertEqual(state.attributes["fan_mode"], "4")
        self.assertEqual(state.attributes["preset_mode"], "recirculation")
        self.assertIn("raw_air_position_code", state.attributes)
        from homeassistant.components.climate import ClimateEntityFeature

        swing_feature = getattr(ClimateEntityFeature, "SWING_MODE", 0)
        self.assertFalse(
            state.attributes["supported_features"] & swing_feature
        )

        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        coordinator.schedule_remote_followup_refresh = Mock()
        self.client._remote_control = Mock(return_value={"code": 0})
        await self.hass.services.async_call(
            "leapmotor", "set_climate",
            {"vin": VIN, "mode": "hot", "temperature": 26, "fan_speed": 6,
             "recirculate": True},
            blocking=True)
        self.client._remote_control.assert_called_once()
        payload = self.client._remote_control.call_args.kwargs["cmd_content"]
        self.assertEqual(payload["mode"], "hot")
        self.assertEqual(payload["position"], "all")
        self.assertEqual(payload["wshld"], "0")
        self.assertEqual(payload["temperature"], "26")
        self.assertEqual(payload["windlevel"], "6")

        with self.assertRaises(vol.Invalid):
            await self.hass.services.async_call(
                "leapmotor", "set_climate",
                {"vin": VIN, "mode": "cold", "air_position": 0},
                blocking=True,
            )

    async def test_climate_schedule_service_preserves_omitted_fields(self):
        entry = await self.load_entry(
            climate_schedule=[
                {
                    "set_id": "abc",
                    "on": "1",
                    "start_time": "2026-12-01 07:30:00",
                    "days": [1, 2],
                    "mode": "cold",
                    "temperature": "22",
                    "windlevel": "4",
                    "circle": "out",
                }
            ]
        )
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        coordinator.schedule_remote_followup_refresh = Mock()
        self.client.set_climate_schedule_for_source = Mock(return_value={"code": 0})
        await self.hass.services.async_call(
            "leapmotor", "set_climate_schedule",
            {"vin": VIN, "start_time": "2026-12-02 08:00:00"},
            blocking=True,
        )
        self.client.set_climate_schedule_for_source.assert_called_once()
        self.assertEqual(
            self.client.set_climate_schedule_for_source.call_args.kwargs["source"],
            "appointment_171",
        )
        kwargs = self.client.set_climate_schedule_for_source.call_args.kwargs
        self.assertEqual(kwargs["temperature"], 22)
        self.assertEqual(kwargs["fan_speed"], 4)
        self.assertEqual(kwargs["mode"], "cold")
        self.assertEqual(kwargs["days"], [1, 2])
        self.assertTrue(kwargs["enabled"])
        self.assertEqual(kwargs["set_id"], "abc")

    async def test_one_shot_presets_reach_select_entities(self):
        await self.load_entry(
            "B10",
            plan={
                "isEnable": 1,
                "percent": 80,
                "beginTime": "23:00",
                "endTime": "07:00",
                "cycles": "0,0,0,0,0,0,0",
                "circulation": 0,
            },
            climate_schedule=[
                {
                    "set_id": "once",
                    "on": "1",
                    "start_time": "2026-12-01 07:30:00",
                    "days": [],
                    "mode": "cold",
                    "temperature": "22",
                    "windlevel": "4",
                }
            ],
        )
        registry = entity_registry.async_get(self.hass)
        for domain, suffix in (
            ("select", "charging_schedule_days"),
            ("select", "climate_schedule_days"),
        ):
            entity_id = registry.async_get_entity_id(
                domain, "leapmotor", f"{VIN}_{suffix}"
            )
            self.assertIsNotNone(entity_id)
            self.assertEqual(self.hass.states.get(entity_id).state, "once")

    async def test_other_models_keep_controls(self):
        await self.load_entry("B10")
        registry = entity_registry.async_get(self.hass)
        self.assertIsNotNone(registry.async_get_entity_id("number", "leapmotor", f"{VIN}_charge_limit_setting"))
        self.assertIsNotNone(registry.async_get_entity_id("switch", "leapmotor", f"{VIN}_charging_schedule"))
        for domain, suffix in (
            ("time", "charging_schedule_end_time"),
            ("select", "charging_schedule_mode"),
            ("select", "charging_schedule_days"),
        ):
            self.assertIsNotNone(
                registry.async_get_entity_id(domain, "leapmotor", f"{VIN}_{suffix}")
            )

    async def test_a10_heating_state_reaches_switch_and_binary_sensor(self):
        entry = await self.load_entry("A10")
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        registry = entity_registry.async_get(self.hass)
        vehicle = self.api.Vehicle(VIN, None, "A10", None, False)
        for value, expected in ((3, "on"), (0, "off"), (1, "on"), (2, "on"), (255, "unknown")):
            data = self.api.normalize_vehicle(vehicle, {"data": {"signal": {"1816": value}}}, None)
            self.client.fetch_data.return_value = {"vehicles": {VIN: data}}
            await coordinator.async_refresh()
            await self.hass.async_block_till_done()
            for domain, key in (("switch", "steering_wheel_heat"), ("binary_sensor", "steering_wheel_heating")):
                entity_id = registry.async_get_entity_id(domain, "leapmotor", f"{VIN}_{key}")
                self.assertIsNotNone(entity_id)
                self.assertEqual(self.hass.states.get(entity_id).state, expected)

    async def test_b10_unreliable_energy_reaches_entities_with_raw_detail(self):
        entry = await self.load_entry("B10")
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        registry = entity_registry.async_get(self.hass)
        vehicle = self.api.Vehicle(VIN, None, "B10", None, False)
        data = self.api.normalize_vehicle(vehicle, {"data": {}}, None, mileage_json={"data": {
            "totalAccumulatedMileage": 17,
            "detail": [{"accumulatedMileage": 17, "accumulatedEnergyConsume": 0}]}})
        self.client.fetch_data.return_value = {"vehicles": {VIN: data}}
        await coordinator.async_refresh()
        await self.hass.async_block_till_done()
        for key, expected in (("last_7_days_energy_kwh", "unknown"), ("last_7_days_mileage_km", "17")):
            entity_id = registry.async_get_entity_id("sensor", "leapmotor", f"{VIN}_{key}")
            state = self.hass.states.get(entity_id)
            self.assertEqual(state.state, expected)
            self.assertEqual(state.attributes["energy_unavailable_reason"], "unreliable_source")
            self.assertTrue(state.attributes["energy_complete"])
            self.assertEqual(state.attributes["energy_scope"], "unconfirmed")
            self.assertEqual(state.attributes["daily_detail"][0]["energy_raw"], 0)

    async def test_t03_wallbox_pause_reaches_evcc_and_cable_entities(self):
        entry = await self.load_entry()
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        registry = entity_registry.async_get(self.hass)
        vehicle = self.api.Vehicle(VIN, None, "T03", None, False)
        for signals, expected in (
            ({"1149": 2, "1178": -8, "1197": 0, "1200": 120}, ("C", "on", "off")),
            ({"1149": 0, "1178": 0, "1197": 1, "1200": 0}, ("B", "on", "unknown")),
            ({"1149": 2, "1178": -8, "1197": 0, "1200": 60}, ("C", "on", "off")),
            ({"1149": 0, "1178": 0, "1197": 0, "1200": 0}, ("A", "off", "off")),
        ):
            data = self.api.normalize_vehicle(vehicle, {"data": {"signal": signals}}, None)
            self.client.fetch_data.return_value = {"vehicles": {VIN: data}}
            await coordinator.async_refresh()
            await self.hass.async_block_till_done()
            for domain, key, state in zip(
                ("sensor", "binary_sensor", "binary_sensor"),
                ("evcc_status", "is_plugged_in", "dc_cable_connected"), expected,
            ):
                entity_id = registry.async_get_entity_id(domain, "leapmotor", f"{VIN}_{key}")
                self.assertEqual(self.hass.states.get(entity_id).state, state)

    async def test_rejected_credentials_start_reauth_and_preserve_entry_on_success(self):
        entry = await self.load_entry()
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        before_data, before_options = dict(entry.data), dict(entry.options)
        before_subentries = dict(entry.subentries)
        self.client.fetch_data.side_effect = self.api.LeapmotorAuthError("Leapmotor login failed: Incorrect account or password")
        await coordinator.async_refresh()
        await self.hass.async_block_till_done()
        self.assertFalse(coordinator.last_update_success)
        self.assertEqual(coordinator.integration_status["last_update_error_code"], "invalid_auth")
        flows = self.hass.config_entries.flow.async_progress()
        self.assertEqual(len(flows), 1)
        flow_id = flows[0]["flow_id"]
        self.assertEqual(flows[0]["step_id"], "reauth_confirm")
        with patch("custom_components.leapmotor.config_flow.validate_input",
                   side_effect=self.api.LeapmotorAuthError("incorrect password")):
            failed = await self.hass.config_entries.flow.async_configure(flow_id, {"password": "bad"})
        self.assertEqual(failed["errors"], {"base": "invalid_auth"})
        self.assertEqual(dict(entry.data), before_data)
        self.client.fetch_data.side_effect = None
        with patch("custom_components.leapmotor.config_flow.validate_input", new=AsyncMock(return_value={})) as validate:
            result = await self.hass.config_entries.flow.async_configure(flow_id, {"password": "replacement"})
        self.assertEqual(result["reason"], "reauth_successful")
        await self.hass.async_block_till_done()
        self.assertEqual(dict(entry.data), {**before_data, "password": "replacement"})
        self.assertEqual(dict(entry.options), before_options)
        self.assertEqual(dict(entry.subentries), before_subentries)
        self.assertEqual(validate.call_args.args[1]["username"], before_data["username"])
        self.assertEqual(validate.call_args.args[1]["device_id"], before_data["device_id"])
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)

    async def test_certificate_and_transient_failures_do_not_start_password_reauth(self):
        entry = await self.load_entry()
        coordinator = self.hass.data["leapmotor"][entry.entry_id]
        for error in (self.api.LeapmotorMissingAppCertError("missing app certificate"),
                      self.api.LeapmotorAccountCertError("account certificate failed"),
                      self.api.LeapmotorApiError("service unavailable")):
            with self.subTest(error=type(error).__name__):
                self.client.fetch_data.side_effect = error
                await coordinator.async_refresh()
                await self.hass.async_block_till_done()
                self.assertFalse(coordinator.last_update_success)
                self.assertEqual(self.hass.config_entries.flow.async_progress(), [])

    async def test_account_reconfigure_updates_password_and_rejects_certificate_failure(self):
        entry = await self.load_entry()
        result = await self.hass.config_entries.flow.async_init(
            "leapmotor", context={"source": "reconfigure", "entry_id": entry.entry_id})
        self.assertEqual(result["step_id"], "reconfigure")
        flow_id = result["flow_id"]
        for error, expected in ((self.api.LeapmotorMissingAppCertError("missing"), "missing_app_cert"),
                                (self.api.LeapmotorAccountCertError("bad certificate"), "account_cert_error"),
                                (self.api.LeapmotorApiError("offline"), "api_refresh_failed")):
            with patch("custom_components.leapmotor.config_flow.validate_input", side_effect=error):
                result = await self.hass.config_entries.flow.async_configure(flow_id, {"password": "replacement"})
            self.assertEqual(result["errors"], {"base": expected})
            self.assertEqual(entry.data["password"], "private-password")
        with patch("custom_components.leapmotor.config_flow.validate_input", new=AsyncMock(return_value={})):
            result = await self.hass.config_entries.flow.async_configure(flow_id, {"password": "replacement"})
        self.assertEqual(result["reason"], "reconfigure_successful")
        await self.hass.async_block_till_done()
        self.assertEqual(entry.data["password"], "replacement")
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)

    async def test_sensor_classes_raw_defaults_and_user_override_survive_reload(self):
        entry = await self.load_entry()
        from homeassistant.components.sensor.const import DEVICE_CLASS_STATE_CLASSES, SensorDeviceClass, SensorStateClass
        self.assertIn(SensorStateClass.MEASUREMENT, DEVICE_CLASS_STATE_CLASSES[SensorDeviceClass.ENERGY_STORAGE])
        registry = entity_registry.async_get(self.hass)
        energy_id = registry.async_get_entity_id("sensor", "leapmotor", f"{VIN}_available_energy_kwh")
        energy = self.hass.states.get(energy_id)
        self.assertEqual(energy.state, "36.13")
        self.assertEqual(energy.attributes["device_class"], "energy_storage")
        self.assertEqual(energy.attributes["state_class"], "measurement")
        for suffix in ("ptc_state", "climate_air_direction"):
            entity_id = registry.async_get_entity_id("sensor", "leapmotor", f"{VIN}_{suffix}")
            self.assertEqual(registry.async_get(entity_id).disabled_by, entity_registry.RegistryEntryDisabler.INTEGRATION)
            self.assertIsNone(self.hass.states.get(entity_id))
        ptc_id = registry.async_get_entity_id("sensor", "leapmotor", f"{VIN}_ptc_state")
        registry.async_update_entity(ptc_id, disabled_by=None)
        await self.hass.config_entries.async_reload(entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertIsNone(registry.async_get(ptc_id).disabled_by)
        self.assertEqual(self.hass.states.get(ptc_id).state, "2")
        mode_id = registry.async_get_entity_id("sensor", "leapmotor", f"{VIN}_ac_operation_mode")
        mode = self.hass.states.get(mode_id)
        self.assertEqual(mode.state, "auto")
        self.assertEqual(mode.attributes["device_class"], "enum")
        self.assertEqual(mode.attributes["options"], ["auto", "manual"])


if __name__ == "__main__":
    unittest.main()
