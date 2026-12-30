"""OpenShark Windows entry point."""

import os
import sys
import ctypes
from threading import Event
from PySide6.QtCore import QLibraryInfo, QTimer, QTranslator

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from OpenShark.qt_ui import Dashboard, QApplication
from OpenShark.monitor import MouseMonitor
from OpenShark.tray import TrayService
from OpenShark.preferences import load as load_preferences
from OpenShark.memory import trim_working_set


def main():
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GuelBDev.OpenShark")
    # A second listener can steal battery reports from the first instance.
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    mutex = kernel32.CreateMutexW(None, False, "Local\\OpenSharkBatteryMonitor")
    if not mutex:
        raise OSError("Não foi possível criar a instância do OpenShark")
    already_running = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    # Opening the app again shows the running panel, even without a tray icon.
    kernel32.CreateEventW.restype = ctypes.c_void_p
    kernel32.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_bool, ctypes.c_wchar_p]
    show_event = ctypes.c_void_p(kernel32.CreateEventW(None, False, False, "Local\\OpenSharkShowPanel"))
    if already_running:
        if "--minimized" not in sys.argv:
            kernel32.SetEvent(show_event)
        kernel32.CloseHandle(show_event)
        kernel32.CloseHandle(ctypes.c_void_p(mutex))
        return
    monitor = MouseMonitor()
    show_request = Event()
    exit_request = Event()
    monitor.start()
    application = QApplication(sys.argv)
    application.setQuitOnLastWindowClosed(False)
    translator = QTranslator()  # Yes/No, OK/Cancel and file dialogs in Portuguese
    if translator.load("qtbase_pt_BR", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        application.installTranslator(translator)
    tray = TrayService(monitor, show_request.set, exit_request.set)
    preferences = load_preferences()
    if preferences["battery_in_taskbar"]:
        tray.start()
    window = Dashboard(monitor, show_request, exit_request, exit_request.set,
                       tray.set_enabled, preferences)
    if "--minimized" not in sys.argv:
        window.show()
    else:
        # Startup from Windows does not need to keep dashboard pages resident.
        QTimer.singleShot(900, trim_working_set)
    show_timer = QTimer()
    show_timer.timeout.connect(
        lambda: kernel32.WaitForSingleObject(show_event, 0) == 0 and show_request.set())
    show_timer.start(300)
    try:
        application.exec()
    finally:
        tray.stop()
        monitor.stop()
        kernel32.CloseHandle(show_event)
        kernel32.CloseHandle(ctypes.c_void_p(mutex))


if __name__ == "__main__":
    main()
