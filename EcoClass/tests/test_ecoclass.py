"""Automated test suite for EcoClass: Smart Energy Saver."""

import unittest

from ecoclass.core.air_quality import (
    adc_voltage_to_sensor_voltage,
    classify_air_quality,
    sensor_voltage_to_adc_voltage,
)
from ecoclass.core.controller import EcoClassController
from ecoclass.core.storage import EcoClassStorage
from ecoclass.hardware.mock_hal import MockHardware
from ecoclass.models import ControlSettings
from ecoclass.web.app import create_app


class TestAirQualityDivider(unittest.TestCase):
    def test_voltage_divider_10k_20k_roundtrip(self):
        # 5.0V from MQ-135 through R1=10k, R2=20k -> 3.3333V at ADS1115 A0
        adc_v = sensor_voltage_to_adc_voltage(5.0)
        self.assertAlmostEqual(adc_v, 3.3333, places=3)
        reconstructed = adc_voltage_to_sensor_voltage(adc_v)
        self.assertAlmostEqual(reconstructed, 5.0, places=3)

    def test_air_quality_categories(self):
        self.assertEqual(classify_air_quality(450), "Good")
        self.assertEqual(classify_air_quality(850), "Moderate")
        self.assertEqual(classify_air_quality(1200), "Poor")
        self.assertEqual(classify_air_quality(1700), "Hazardous")


class TestEcoClassController(unittest.TestCase):
    def setUp(self):
        self.hw = MockHardware()
        self.storage = EcoClassStorage(db_path=":memory:")
        self.settings = ControlSettings(
            pir_debounce_readings=3,
            auto_shutdown_timeout_sec=600,
            temp_fan_low_c=24.0,
            temp_fan_med_c=27.0,
            temp_fan_high_c=30.0,
            exhaust_temp_threshold_c=30.0,
            exhaust_aqi_ppm_threshold=1000.0,
        )
        self.ctrl = EcoClassController(
            hardware=self.hw,
            storage=self.storage,
            settings=self.settings,
            telemetry_log_every_n_ticks=1,
        )

    def tearDown(self):
        self.storage.close()

    def _confirm_occupancy(self, start_t: float = 100.0) -> float:
        self.hw.set_inputs(pir_raw=True)
        for i in range(3):
            snap = self.ctrl.step(now=start_t + i)
        self.assertTrue(snap.occupied)
        return start_t + 2

    def test_pir_3_reading_debounce_filters_false_triggers(self):
        self.hw.set_inputs(pir_raw=False, is_daylight=False, temperature_c=28.0)
        # Inject a 2-tick false trigger (below 3 required)
        self.hw.inject_pir_glitch(ticks=2)
        s1 = self.ctrl.step(now=1.0)
        self.assertFalse(s1.occupied)
        self.assertEqual(s1.pir_debounce_count, 1)

        s2 = self.ctrl.step(now=2.0)
        self.assertFalse(s2.occupied)
        self.assertEqual(s2.pir_debounce_count, 2)

        # Next reading drops LOW -> debounce resets, glitch filtered!
        s3 = self.ctrl.step(now=3.0)
        self.assertFalse(s3.occupied)
        self.assertEqual(s3.pir_debounce_count, 0)
        self.assertFalse(s3.actuators.light_on)
        self.assertEqual(s3.actuators.fan_pwm_pct, 0)

        events = self.storage.get_recent_events(limit=10)
        self.assertTrue(any(e["event_type"] == "PIR_GLITCH_FILTERED" for e in events))

        # Now sustained 3 HIGH readings confirm occupancy
        self.hw.set_inputs(pir_raw=True)
        self.assertFalse(self.ctrl.step(now=4.0).occupied)
        self.assertFalse(self.ctrl.step(now=5.0).occupied)
        confirmed = self.ctrl.step(now=6.0)
        self.assertTrue(confirmed.occupied)
        self.assertTrue(confirmed.actuators.light_on)
        self.assertEqual(confirmed.actuators.fan_pwm_pct, 70)

    def test_ldr_daylight_suppresses_lights(self):
        self.hw.set_inputs(is_daylight=True, temperature_c=25.0)
        t = self._confirm_occupancy(10.0)
        snap = self.ctrl.step(now=t + 1)
        self.assertTrue(snap.occupied)
        self.assertFalse(snap.actuators.light_on)
        self.assertEqual(snap.actuators.fan_pwm_pct, 40)

        # Daylight disappears -> lights turn ON
        self.hw.set_inputs(is_daylight=False)
        snap2 = self.ctrl.step(now=t + 2)
        self.assertTrue(snap2.actuators.light_on)

    def test_dynamic_pwm_fan_speed_levels(self):
        t = self._confirm_occupancy(10.0)

        cases = [
            (22.5, 0),
            (24.0, 40),
            (26.9, 40),
            (27.0, 70),
            (29.5, 70),
            (30.0, 100),
            (34.0, 100),
        ]
        for idx, (temp, expected_pwm) in enumerate(cases, start=1):
            self.hw.set_inputs(temperature_c=temp, air_quality_ppm=450.0)
            snap = self.ctrl.step(now=t + idx)
            self.assertEqual(snap.actuators.fan_pwm_pct, expected_pwm, f"Failed for temp={temp}")

    def test_exhaust_fan_temperature_and_mq135_air_quality(self):
        t = self._confirm_occupancy(10.0)

        # Comfortable temp & clean air -> Exhaust OFF
        self.hw.set_inputs(temperature_c=25.0, air_quality_ppm=500.0)
        self.assertFalse(self.ctrl.step(now=t + 1).actuators.exhaust_on)

        # High temp (>=30°C) while occupied -> Exhaust ON
        self.hw.set_inputs(temperature_c=31.0, air_quality_ppm=500.0)
        self.assertTrue(self.ctrl.step(now=t + 2).actuators.exhaust_on)

        # Cool temp (23°C) but poor MQ-135 air quality (>=1000 ppm) -> Exhaust ON
        self.hw.set_inputs(temperature_c=23.0, air_quality_ppm=1200.0)
        snap = self.ctrl.step(now=t + 3)
        self.assertEqual(snap.actuators.fan_pwm_pct, 0)
        self.assertTrue(snap.actuators.exhaust_on)

    def test_auto_shutdown_timeout_10_minutes(self):
        self.hw.set_inputs(is_daylight=False, temperature_c=28.0, air_quality_ppm=500.0)
        t_last_motion = self._confirm_occupancy(100.0)

        # Everyone leaves room
        self.hw.set_inputs(pir_raw=False)

        # After 599s -> still active with 1s remaining
        snap_before = self.ctrl.step(now=t_last_motion + 599.0)
        self.assertTrue(snap_before.occupied)
        self.assertTrue(snap_before.actuators.light_on)
        self.assertAlmostEqual(snap_before.shutdown_remaining_sec, 1.0, places=1)

        # At 600s -> auto-shutdown turns everything OFF!
        snap_after = self.ctrl.step(now=t_last_motion + 600.0)
        self.assertFalse(snap_after.occupied)
        self.assertFalse(snap_after.actuators.light_on)
        self.assertEqual(snap_after.actuators.fan_pwm_pct, 0)
        self.assertFalse(snap_after.actuators.exhaust_on)

    def test_teacher_emergency_button_latch_and_reset(self):
        self.hw.set_inputs(emergency_button_pressed=True)
        snap = self.ctrl.step(now=1.0)
        self.assertTrue(snap.emergency_active)
        self.assertTrue(snap.actuators.buzzer_on)
        self.assertTrue(snap.actuators.emergency_led_on)

        # Next tick button is released -> alert MUST stay latched!
        snap2 = self.ctrl.step(now=2.0)
        self.assertTrue(snap2.emergency_active)
        self.assertTrue(snap2.actuators.emergency_led_on)

        # Explicit reset clears alarm
        self.ctrl.reset_emergency()
        snap3 = self.ctrl.step(now=3.0)
        self.assertFalse(snap3.emergency_active)
        self.assertFalse(snap3.actuators.buzzer_on)
        self.assertFalse(snap3.actuators.emergency_led_on)

    def test_calibration_offset_and_manual_override(self):
        self.hw.set_inputs(temperature_c=25.0)
        self.ctrl.update_settings({"temp_calibration_offset_c": 2.5})
        snap = self.ctrl.step(now=1.0)
        self.assertAlmostEqual(snap.sensors.temperature_c, 27.5, places=1)

        self.ctrl.update_settings({
            "auto_mode": False,
            "manual_light_on": True,
            "manual_fan_pwm_pct": 85,
            "manual_exhaust_on": True,
        })
        snap_m = self.ctrl.step(now=2.0)
        self.assertTrue(snap_m.actuators.light_on)
        self.assertEqual(snap_m.actuators.fan_pwm_pct, 85)
        self.assertTrue(snap_m.actuators.exhaust_on)


class TestWebAPI(unittest.TestCase):
    def setUp(self):
        self.hw = MockHardware()
        self.storage = EcoClassStorage(db_path=":memory:")
        self.ctrl = EcoClassController(self.hw, self.storage, telemetry_log_every_n_ticks=1)
        self.ctrl.step(now=1.0)
        self.app = create_app(self.ctrl)
        self.client = self.app.test_client()

    def tearDown(self):
        self.storage.close()

    def test_dashboard_and_api_endpoints(self):
        self.assertEqual(self.client.get("/").status_code, 200)

        status_res = self.client.get("/api/status")
        self.assertEqual(status_res.status_code, 200)
        data = status_res.get_json()
        self.assertTrue(data["is_simulator"])
        self.assertIn("snapshot", data)

        # Apply scenario & test emergency API
        sc_res = self.client.post("/api/sim/scenario", json={"scenario": "hot_crowded_stuffy"})
        self.assertEqual(sc_res.status_code, 200)

        em_res = self.client.post("/api/emergency/trigger")
        self.assertTrue(em_res.get_json()["snapshot"]["emergency_active"])

        rst_res = self.client.post("/api/emergency/reset")
        self.assertFalse(rst_res.get_json()["snapshot"]["emergency_active"])

        # CSV export
        csv_res = self.client.get("/api/export/csv")
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("air_quality_ppm", csv_res.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
