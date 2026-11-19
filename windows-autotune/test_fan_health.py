"""No equipment required: fan PWM/tach failure-mode regression tests."""
import unittest
from fan_health import FanHealth,fan_readings

def sample(duty0=85, rpm0=1720, duty1=85, rpm1=0):
    return {"thermal":{"fans":[
        {"speed":duty0,"rpm":rpm0},
        {"speed":duty1,"rpm":rpm1}
    ]},"power":{"voltage":11.9}}

class TestFanHealth(unittest.TestCase):
    def test_never_confuse_supply_voltage_with_fan_voltage(self):
        readings=fan_readings(sample())
        self.assertEqual(readings[0]["commanded_duty_pct"],85)
        self.assertEqual(readings[1]["measured_rpm"],0)
        self.assertIsNone(readings[1]["fan_header_voltage_v"])
    def test_running_single_fan_unused_second_channel_never_faults(self):
        # Observed NerdQAxe++ profile: M2 reports ~1700 RPM while M1 has
        # zero tach feedback despite both receiving PWM commands.
        h=FanHealth()
        for _ in range(15):
            self.assertEqual(h.observe(sample()),[])
        self.assertEqual(h.public()["observed_running_channels"],[0])
        self.assertEqual(h.public()["no_tach_advisories"],[])
        self.assertEqual(h.public()["fan_channels"][1]["observation"],
                         "presence_unverified")

    def test_three_no_tach_readings_once_and_two_good_to_clear(self):
        h=FanHealth()
        h.observe(sample(rpm1=1200))  # Establish this channel has a tach.
        self.assertEqual(h.observe(sample()),[])
        self.assertEqual(h.observe(sample()),[])
        triggered=h.observe(sample())
        self.assertEqual(len(triggered),1)
        self.assertIn("Fan channel 1",triggered[0][1])
        self.assertIn(1,h.public()["no_tach_advisories"])
        self.assertEqual(h.observe(sample()),[])
        self.assertEqual(h.observe(sample(rpm1=1200)),[])
        cleared=h.observe(sample(rpm1=1200))
        self.assertEqual(len(cleared),1)
        self.assertEqual(h.public()["no_tach_advisories"],[])

    def test_loss_of_known_channel_zero_triggers_advisory(self):
        h=FanHealth()
        h.observe(sample())
        for _ in range(2):
            self.assertEqual(h.observe(sample(rpm0=0)),[])
        alerts=h.observe(sample(rpm0=0))
        self.assertEqual(len(alerts),1)
        self.assertIn("Fan channel 0",alerts[0][1])
        self.assertNotIn(1,h.public()["no_tach_advisories"])
    def test_idle_command_not_fault(self):
        h=FanHealth()
        for _ in range(5): self.assertEqual(h.observe(sample(duty1=20,rpm1=0)),[])
        self.assertEqual(h.public()["no_tach_advisories"],[])
    def test_missing_sensor_does_not_fake_valid_rpm(self):
        h=FanHealth()
        self.assertEqual(h.observe({"thermal":{"fans":[{"speed":85,"rpm":float("nan")}]}}),[])
        self.assertFalse(h.public()["available"])
    def test_invalid_payload_and_channel_limits(self):
        self.assertEqual(fan_readings({"thermal":{"fans":[{"speed":-3,"rpm":0}]}}),[])
        self.assertEqual(fan_readings({"thermal":{"fans":[{"speed":80,"rpm":False}]}}),[])
        self.assertEqual(fan_readings({"thermal":{"fans":[{"speed":80,"rpm":500.5}]}}),[])
    def test_absent_reading_not_proof_of_recovery(self):
        h=FanHealth()
        h.observe(sample(rpm1=1400))
        for _ in range(3):h.observe(sample())
        self.assertIn(1,h.advisories)
        h.observe({"thermal":{"fans":[]}})
        # Missing telemetry should not clear a previously suspected no-tach issue.
        self.assertIn(1,h.advisories)

if __name__=="__main__": unittest.main()
