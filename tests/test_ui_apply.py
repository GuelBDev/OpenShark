import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from OpenShark import qt_ui
from OpenShark.monitor import BatteryState
from OpenShark.profiles import ProfileStore


class FakeMonitor:
    def __init__(self):
        self.sent = []
        self.results = []

    def snapshot(self):
        return BatteryState()

    def apply(self, profile, section):
        self.sent.append((profile.copy(), section))

    def poll_result(self):
        return self.results.pop(0) if self.results else None


class ApplyButtonTests(unittest.TestCase):
    def test_minimize_to_tray_trims_dashboard_working_set(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(qt_ui, "ProfileStore",
                              lambda: ProfileStore(Path(directory) / "profiles.json")), \
                 patch.object(qt_ui, "trim_working_set") as trim:
                window = qt_ui.Dashboard(FakeMonitor(), Event(), Event(), lambda: None)
                window.show()
                window.move_to_background()
                QTest.qWait(300)
                self.assertFalse(window.isVisible())
                trim.assert_called_once_with()
                window.minimize_to_tray = False
                window.close()

    def _window(self, directory, monitor, **preferences):
        QApplication.instance() or QApplication([])
        with patch.object(qt_ui, "ProfileStore",
                          lambda: ProfileStore(Path(directory) / "profiles.json")):
            window = qt_ui.Dashboard(monitor, Event(), Event(), lambda: None, preferences={
                "onboarding_complete": True, "battery_in_taskbar": False, **preferences})
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.timer.stop)
        return window

    def test_changes_made_while_busy_are_sent_afterwards(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = FakeMonitor()
            window = self._window(directory, monitor)
            window.poll(500)
            window.poll(250)
            window.poll(125)
            window.remap(4, "Mudo")
            self.assertEqual([s for _, s in monitor.sent], ["polling"])
            for _ in range(3):
                monitor.results.append(("x", True, "ACK"))
                window.tick()
            self.assertEqual([(p["polling"], s) for p, s in monitor.sent],
                             [(500, "polling"), (125, "polling"), (125, "buttons")])
            self.assertFalse(window.busy)

    def test_left_click_cannot_be_lost(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = FakeMonitor()
            window = self._window(directory, monitor)
            window.button_menus[0].setCurrentText("Mudo")
            self.assertEqual(window.button_menus[0].currentText(), "Clique esquerdo")
            self.assertEqual(monitor.sent, [])

    def test_stage_marker_is_sent_and_saved_when_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = FakeMonitor()
            window = self._window(directory, monitor)
            window.choose_stage(5)
            self.assertEqual(monitor.sent[-1][0]["active_stage"], 5)
            self.assertEqual(window.store.current["active_stage"], 3)
            monitor.results.append(("dpi", True, "ACK"))
            window.tick()
            self.assertEqual(window.store.current["active_stage"], 5)

    def test_typed_dpi_is_rounded_and_slider_round_trips(self):
        with tempfile.TemporaryDirectory() as directory:
            window = self._window(directory, FakeMonitor())
            field, slider = window.dpi_values[0], window.dpi_sliders[0]
            for typed, expected in (("1234", 1200), ("50", 100), ("99999", 18000)):
                field.setText(typed)
                self.assertEqual(field.value(), expected)
            slider.setValue(slider.maximum())
            self.assertEqual(field.value(), 18000)
            slider.setValue(slider.minimum())
            self.assertEqual(field.value(), 100)
            field.setValue(800)
            QTest.keyClick(slider, Qt.Key_Up)
            self.assertEqual(field.value(), 900)

    def test_notices_while_hidden(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = FakeMonitor()
            window = self._window(directory, monitor)
            state = BatteryState(connected=True, model="R1", percent=60, estimate=51)
            with patch.object(window.dpi_toast, "show_message") as dpi, \
                 patch.object(window.battery_toast, "show_message") as battery:
                window.notify(replace(state, active_stage=2, stage_event=1))
                window.notify(replace(state, active_stage=2, stage_event=1))
                window.notify(replace(state, percent=50, estimate=50, active_stage=2, stage_event=2))
                self.assertEqual([c.args[0] for c in dpi.call_args_list], ["1000 DPI"] * 2)
                self.assertEqual([c.args[0] for c in battery.call_args_list], ["50%"])
                window.preferences["dpi_notice"] = False
                window.notify(replace(state, active_stage=1, stage_event=3))
                self.assertEqual(dpi.call_count, 2)

    def test_dpi_is_saved_only_after_confirmation(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory:
            monitor = FakeMonitor()
            with patch.object(qt_ui, "ProfileStore",
                              lambda: ProfileStore(Path(directory) / "profiles.json")):
                window = qt_ui.Dashboard(monitor, Event(), Event(), lambda: None)
            window.show()
            app.processEvents()
            window.dpi_values[0].setValue(100)
            QTest.mouseClick(window.apply_button, Qt.LeftButton)
            self.assertEqual(monitor.sent[-1][0]["dpi"][0], 100)
            self.assertEqual(window.store.current["dpi"][0], 800)
            self.assertFalse(window.apply_button.isEnabled())
            monitor.results.append(("dpi", False, "Sem ACK"))
            window.tick()
            self.assertEqual(window.store.current["dpi"][0], 800)
            QTest.mouseClick(window.apply_button, Qt.LeftButton)
            monitor.results.append(("dpi", True, "ACK"))
            window.tick()
            self.assertEqual(window.store.current["dpi"][0], 100)
            self.assertTrue(window.apply_button.isEnabled())
            window.minimize_to_tray = False
            window.close()
