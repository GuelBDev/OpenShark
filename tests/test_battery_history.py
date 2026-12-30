import json
import tempfile
import unittest
from pathlib import Path

from OpenShark.alerts import BatteryStepAlert
from OpenShark.battery import BatteryTracker, format_duration
from OpenShark.monitor import BatteryState, MouseMonitor, pick_candidate
from OpenShark.overlay import is_fullscreen
from OpenShark.tray import describe


class TrackerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "battery.json"
        self.tracker = BatteryTracker(self.path)
        self.now = 1_000_000.0

    def feed(self, raw, minutes, charging=False, step=10, **extra):
        """Report `raw` every 30 s for `minutes`; return all readings."""
        readings = []
        for _ in range(int(minutes * 2)):
            self.now += 30
            readings.append(self.tracker.update("R1", raw, charging, step, now=self.now, **extra))
        return readings

    def test_charging_climbs_one_percent_at_a_time(self):
        # A physical R1 kept reporting 50% on the cable and 80% once unplugged.
        readings = self.feed(50, 36, charging=True)
        values = [r.estimate for r in readings]
        self.assertEqual(values, sorted(values))
        self.assertAlmostEqual(values[-1], 79, delta=1)
        self.assertAlmostEqual(readings[-1].remaining_seconds / 60, 24, delta=1.5)
        self.assertEqual(self.feed(80, 1)[-1].estimate, 80)
        last = self.feed(80, 120, charging=True)[-1]
        self.assertEqual((last.estimate, last.remaining_seconds), (99, None))

    def test_discharging_falls_and_stays_inside_the_step(self):
        values = [r.estimate for r in self.feed(50, 60 * 12)]
        self.assertEqual(sorted(set(values)), list(range(41, 51)))
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertEqual(self.feed(40, 1)[0].estimate, 40)

    def test_advertised_averages_until_measured(self):
        for model, expected in (("R1", (65, 2)), ("X11", (65, 2.5)), ("X6", (200, 2.5))):
            reading = self.tracker.update(model, 50, False, 10, now=1.0)
            self.assertEqual((reading.discharge_hours, reading.charge_hours), expected)
            self.assertFalse(reading.discharge_measured or reading.charge_measured)
            self.assertAlmostEqual(reading.remaining_seconds / 3600, expected[0] / 2)

    def test_direct_percentage_is_never_estimated(self):
        for reading in self.feed(73, 120, step=1):
            self.assertEqual((reading.estimate, reading.approximate), (73, False))

    def test_averages_need_a_whole_level_and_survive_restart(self):
        self.assertFalse(self.feed(90, 60)[-1].discharge_measured)  # started mid-level
        self.assertFalse(self.feed(80, 240)[-1].discharge_measured)
        reading = self.feed(70, 1)[-1]
        self.assertTrue(reading.discharge_measured)
        self.assertAlmostEqual(reading.discharge_hours, 40, delta=0.2)
        self.assertAlmostEqual(reading.remaining_seconds / 3600, 28, delta=0.3)
        self.tracker.save()
        self.tracker = BatteryTracker(self.path)
        self.assertAlmostEqual(self.feed(70, 1)[-1].discharge_hours, 40, delta=0.2)

    def test_time_with_the_pc_off_is_not_usage(self):
        self.feed(90, 10)
        self.feed(80, 60)
        self.now += 8 * 3600
        self.feed(80, 60)
        self.assertFalse(self.feed(70, 1)[-1].discharge_measured)

    def test_charge_average(self):
        self.feed(40, 5, charging=True)
        self.feed(50, 15, charging=True)
        self.assertAlmostEqual(self.feed(60, 1, charging=True)[-1].charge_hours, 2.5, delta=0.1)

    def test_charge_is_learned_even_if_the_level_freezes_on_the_cable(self):
        self.feed(30, 75, charging=True)
        self.assertAlmostEqual(self.feed(80, 1)[-1].charge_hours, 2.5, delta=0.1)

    def test_voltage_wobble_is_ignored_but_a_real_rise_is_not(self):
        self.feed(60, 5)
        self.feed(50, 5)
        self.assertLessEqual(self.feed(60, 5)[-1].estimate, 50)
        self.assertEqual(self.feed(90, 1)[-1].estimate, 90)

    def test_full_charge_and_damaged_file(self):
        reading = self.feed(100, 1, charging=True, full=True)[-1]
        self.assertEqual((reading.estimate, reading.remaining_seconds), (100, None))
        for content in ("lixo", "[]", '{"devices": {"R1": {"raw": "x"}}}',
                        json.dumps({"devices": {"R1": {"samples": 3}}})):
            self.path.write_text(content, encoding="utf-8")
            self.assertEqual(BatteryTracker(self.path).update("R1", 50, False, 10).estimate, 50)

    def test_duration_format(self):
        self.assertEqual([format_duration(h) for h in (0.75, 1.97, 2, 52.3)],
                         ["45 min", "1 h 58 min", "2 h", "52 h"])


class NoticeTests(unittest.TestCase):
    def fired(self, levels, step, charging=False):
        alert = BatteryStepAlert()
        return [level for level in levels if alert.should_notify(BatteryState(
            connected=True, model="R1", percent=level, estimate=level, charging=charging), step)]

    def test_every_multiple_fires_once(self):
        falling = range(62, 38, -1)
        self.assertEqual(self.fired(falling, 10), [60, 50, 40])
        self.assertEqual(self.fired(falling, 5), [60, 55, 50, 45, 40])
        self.assertEqual(self.fired(falling, 0), [])
        self.assertEqual(self.fired(range(38, 62), 10, charging=True), [])
        self.assertEqual(self.fired([58, 47], 10), [47])

    def test_only_fullscreen_windows_hide_the_notice(self):
        monitor = (0, 0, 1920, 1080)
        self.assertTrue(is_fullscreen("Game", 0x94000000, monitor, monitor))
        self.assertFalse(is_fullscreen("Notepad", 0x15CF0000, (-8, -8, 1928, 1088), monitor))
        self.assertFalse(is_fullscreen("Notepad", 0x94000000, (0, 0, 1920, 1040), monitor))
        self.assertFalse(is_fullscreen("WorkerW", 0x96000000, monitor, monitor))

    def test_tooltip(self):
        state = BatteryState(connected=True, model="R1", percent=50, estimate=46,
                             approximate=True, charging=True, remaining_seconds=2400)
        self.assertEqual(describe(state), "Attack Shark R1 · ≈46% · carregando\n40 min para completar")
        self.assertIn("desconectado", describe(BatteryState()))


class MonitorTests(unittest.TestCase):
    RECEIVER = {"vendor_id": 0x1D57, "product_id": 0xFA60, "usage_page": 10, "path": b"r"}
    CABLE = {"vendor_id": 0x1D57, "product_id": 0xFA61, "usage_page": 10, "path": b"c",
             "product_string": "R1mouse"}

    def monitor(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        monitor = MouseMonitor(object(), BatteryTracker(Path(folder.name) / "battery.json"))
        monitor._identities = {}
        monitor._identity_path = Path(folder.name) / "devices.json"
        return monitor

    def test_cable_has_priority_in_any_order(self):
        both = [self.RECEIVER, self.CABLE]
        self.assertIs(pick_candidate(both), self.CABLE)
        self.assertIs(pick_candidate(both[::-1]), self.CABLE)
        self.assertIs(pick_candidate([self.RECEIVER]), self.RECEIVER)
        self.assertIsNone(pick_candidate([]))

    def test_wired_r1_shows_the_percentage(self):
        monitor = self.monitor()
        state = monitor._initial_state(self.CABLE, [self.CABLE], BatteryState())
        state = monitor._handle([3, 0x10, 0x40, 3, 5], state, self.CABLE, [self.CABLE])
        self.assertEqual((state.model, state.wired, state.charging, state.level),
                         ("R1", True, True, 50))
        # Unplugging keeps the last value until the receiver reports.
        after = monitor._initial_state(self.RECEIVER, [self.RECEIVER], state)
        self.assertEqual((after.wired, after.level, after.charging), (False, 50, None))

    def test_identity_is_written_only_when_it_changes(self):
        monitor = self.monitor()
        monitor._identify(self.CABLE, [self.CABLE])
        monitor._identity_path.unlink()
        monitor._identify(self.CABLE, [self.CABLE])
        self.assertFalse(monitor._identity_path.exists())

    def test_stage_presses_are_counted_across_reconnections(self):
        monitor = self.monitor()
        events = [monitor._handle([3, 0x10, 0x10, 2, 0], BatteryState(), self.CABLE,
                                  [self.CABLE]).stage_event for _ in range(2)]
        self.assertEqual(events, [1, 2])

    def test_first_false_full_report_of_x11_is_skipped(self):
        monitor = self.monitor()
        state = monitor._handle([3, 0x55, 0x40, 1, 100], BatteryState(), self.RECEIVER, [])
        self.assertIsNone(state.percent)
        state = monitor._handle([3, 0x55, 0x40, 1, 69], state, self.RECEIVER, [])
        self.assertEqual((state.level, state.approximate), (69, False))


if __name__ == "__main__":
    unittest.main()
