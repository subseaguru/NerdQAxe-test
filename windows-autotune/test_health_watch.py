"""Pure-Python tests; no real mining hardware or network calls."""
import unittest
from health_watch import HealthWatch


def sample(**kw):
    d = dict(uptime=3600, gh1m=4800, asics=4, boardError=0, shutdown=False,
             asic_temp=50.0, vr_temp=52.0)
    d.update(kw)
    return d


class HealthWatchTests(unittest.TestCase):
    def test_regular_operation_produces_no_alert(self):
        watcher = HealthWatch()
        for _ in range(10):
            self.assertEqual(watcher.observe(sample()), [])
        self.assertEqual(watcher.snapshot()['active'], [])

    def test_transient_hash_drop_is_not_an_incident(self):
        watcher = HealthWatch()
        watcher.observe(sample(gh1m=0))
        watcher.observe(sample(gh1m=4800))
        watcher.observe(sample(gh1m=0))
        self.assertEqual(watcher.snapshot()['active'], [])

    def test_sustained_stall_alerts_once_and_clears_twice(self):
        watcher = HealthWatch()
        for _ in range(2):
            self.assertEqual(watcher.observe(sample(gh1m=0)), [])
        events = watcher.observe(sample(gh1m=0))
        self.assertEqual([i['code'] for i in events], ['hash_stalled'])
        self.assertEqual(watcher.observe(sample(gh1m=0)), [])
        self.assertEqual(watcher.observe(sample()), [])
        self.assertEqual(watcher.observe(sample())[0]['status'], 'cleared')

    def test_booting_does_not_trigger_stalled_hash(self):
        watcher = HealthWatch()
        for _ in range(6):
            watcher.observe(sample(uptime=200, gh1m=0))
        self.assertEqual(watcher.snapshot()['active'], [])

    def test_loss_of_asic_is_debounced(self):
        watcher = HealthWatch()
        watcher.observe(sample(asics=3))
        self.assertEqual(watcher.observe(sample(asics=3))[0]['code'], 'asic_fault')

    def test_thermal_alert_separates_asic_from_regulator(self):
        watcher = HealthWatch()
        watcher.observe(sample(vr_temp=80, asic_temp=49))
        alerts = watcher.observe(sample(vr_temp=80, asic_temp=49))
        self.assertEqual([i['code'] for i in alerts], ['vr_overtemp'])

    def test_offline_stays_offline_not_stalled(self):
        watcher = HealthWatch()
        watcher.observe(sample())
        for _ in range(2):
            self.assertEqual(watcher.unavailable(), [])
        self.assertEqual(watcher.unavailable()[0]['code'], 'telemetry_offline')
        self.assertEqual([i['code'] for i in watcher.snapshot()['active']], ['telemetry_offline'])
        watcher.observe(sample())
        changes = watcher.observe(sample())
        self.assertEqual(changes[0]['status'], 'cleared')

    def test_bad_telemetry_fails_closed(self):
        watcher = HealthWatch()
        with self.assertRaises(ValueError):
            watcher.observe(sample(gh1m=float('nan')))
        self.assertEqual(watcher.snapshot()['active'], [])

    def test_switching_miners_clears_previous_incidents(self):
        watcher = HealthWatch()
        for _ in range(3):
            watcher.unavailable()
        self.assertEqual(len(watcher.snapshot()['active']), 1)
        watcher.new_target()
        self.assertEqual(watcher.snapshot()['active'], [])
        self.assertEqual(watcher.snapshot()['history'], [])

    def test_paused_tuning_resets_debounce_without_changing_active(self):
        watcher = HealthWatch()
        watcher.observe(sample(gh1m=0))
        watcher.reset()
        watcher.observe(sample(gh1m=0))
        self.assertEqual(watcher.snapshot()['active'], [])


if __name__ == '__main__':
    unittest.main()
