"""On-screen notices that never take focus nor appear over a fullscreen app.

Activating any window, or placing a topmost one over an exclusive-fullscreen
game, makes Windows minimize the game. The notice therefore cannot be activated
or clicked, and is only shown on a monitor without a fullscreen window.
"""

import ctypes
from ctypes import wintypes
import os

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QWidget


# Shell surfaces that cover a whole monitor without being fullscreen apps.
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                 "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow",
                 "MultitaskingViewFrame", "ForegroundStaging"}
WS_CAPTION = 0x00C00000
GA_ROOT = 2
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
MONITOR_DEFAULTTONEAREST = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def _user32():
    user32 = ctypes.WinDLL("user32")
    for name, result, arguments in (
            ("GetForegroundWindow", wintypes.HWND, []),
            ("WindowFromPoint", wintypes.HWND, [wintypes.POINT]),
            ("GetAncestor", wintypes.HWND, [wintypes.HWND, wintypes.UINT]),
            ("GetClassNameW", ctypes.c_int, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]),
            ("GetWindowRect", wintypes.BOOL, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]),
            ("GetWindowLongW", wintypes.LONG, [wintypes.HWND, ctypes.c_int]),
            ("SetWindowLongW", wintypes.LONG, [wintypes.HWND, ctypes.c_int, wintypes.LONG]),
            ("MonitorFromPoint", wintypes.HMONITOR, [wintypes.POINT, wintypes.DWORD]),
            ("MonitorFromWindow", wintypes.HMONITOR, [wintypes.HWND, wintypes.DWORD]),
            ("GetMonitorInfoW", wintypes.BOOL, [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)])):
        function = getattr(user32, name)
        function.restype, function.argtypes = result, arguments
    return user32


def covers(window, monitor):
    """True when rectangle (left, top, right, bottom) hides the whole monitor."""
    return (window[0] <= monitor[0] and window[1] <= monitor[1]
            and window[2] >= monitor[2] and window[3] >= monitor[3])


def is_fullscreen(class_name, style, window, monitor):
    # A maximized window keeps its caption, even with an auto-hidden taskbar.
    return (class_name not in SHELL_CLASSES and style & WS_CAPTION != WS_CAPTION
            and covers(window, monitor))


def exclusive_fullscreen():
    state = ctypes.c_int()
    result = ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    return result == 0 and state.value == QUNS_RUNNING_D3D_FULL_SCREEN


def fullscreen_at(x, y):
    """Is a fullscreen window covering the monitor at this physical point?"""
    user32 = _user32()
    point = wintypes.POINT(int(x), int(y))
    monitor = user32.MonitorFromPoint(point, MONITOR_DEFAULTTONEAREST)
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return True  # unknown: staying hidden is the safe side
    area = info.rcMonitor
    windows = [user32.GetAncestor(user32.WindowFromPoint(point), GA_ROOT)]
    foreground = user32.GetForegroundWindow()
    if foreground and user32.MonitorFromWindow(foreground, MONITOR_DEFAULTTONEAREST) == monitor:
        windows.append(foreground)
    for handle in filter(None, windows):
        rect = wintypes.RECT()
        name = ctypes.create_unicode_buffer(256)
        if not user32.GetWindowRect(handle, ctypes.byref(rect)):
            continue
        user32.GetClassNameW(handle, name, 256)
        if is_fullscreen(name.value, user32.GetWindowLongW(handle, GWL_STYLE),
                         (rect.left, rect.top, rect.right, rect.bottom),
                         (area.left, area.top, area.right, area.bottom)):
            return True
    return False


def available_screen():
    """Screen under the cursor, another free one, or None if all are taken."""
    if os.name == "nt" and exclusive_fullscreen():
        return None
    current = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    if current is None:
        return None
    for screen in [current] + [s for s in QGuiApplication.screens() if s is not current]:
        # Qt keeps the physical origin of each screen and scales only its size.
        area, ratio = screen.geometry(), screen.devicePixelRatio()
        if os.name != "nt" or not fullscreen_at(area.x() + area.width() * ratio / 2,
                                                area.y() + area.height() * ratio / 2):
            return screen
    return None


class Toast(QWidget):
    """Small dark card; corner is 'center' (above the taskbar) or 'right'."""

    def __init__(self, corner="center", duration=1500):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput
                         | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(250, 86)
        if os.name == "nt" and QGuiApplication.platformName() == "windows":
            user32, handle = _user32(), int(self.winId())
            user32.SetWindowLongW(handle, GWL_EXSTYLE,
                                  user32.GetWindowLongW(handle, GWL_EXSTYLE) | WS_EX_NOACTIVATE)
        self.corner = corner
        self.title = self.detail = ""
        self.color = "#ff790d"
        self.segments = 0
        self.active = 0
        self.fraction = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(duration)
        self._timer.timeout.connect(self.hide)

    def show_message(self, title, detail, color, segments=0, active=0, fraction=None):
        """Show or refresh the notice. Returns False if a fullscreen app is on."""
        screen = available_screen()
        if screen is None:
            self._timer.stop()
            self.hide()
            return False
        self.title, self.detail, self.color = title, detail, color
        self.segments, self.active, self.fraction = segments, active, fraction
        area = screen.availableGeometry()
        x = (area.right() - self.width() - 14 if self.corner == "right"
             else area.center().x() - self.width() // 2)
        self.move(x, area.bottom() - self.height() - (14 if self.corner == "right" else 48))
        self.update()
        self.show()
        self._timer.start()
        return True

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        card = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        fill = QLinearGradient(card.topLeft(), card.bottomRight())
        fill.setColorAt(0, QColor(25, 33, 43, 245))
        fill.setColorAt(1, QColor(6, 10, 14, 245))
        p.setBrush(fill)
        p.setPen(QPen(QColor("#385066"), 1))
        p.drawRoundedRect(card, 14, 14)
        accent = QColor(self.color)
        p.setPen(Qt.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(QRectF(14, 18, 4, 50), 2, 2)
        title = QFont("Segoe UI")
        title.setPixelSize(24)
        title.setWeight(QFont.DemiBold)
        p.setFont(title)
        p.setPen(QColor("#eef2f7"))
        p.drawText(QRectF(30, 10, self.width() - 44, 32), Qt.AlignVCenter, self.title)
        detail = QFont("Segoe UI")
        detail.setPixelSize(12)
        p.setFont(detail)
        p.setPen(QColor("#a6b9cc"))
        p.drawText(QRectF(30, 40, self.width() - 44, 18), Qt.AlignVCenter, self.detail)
        track = QRectF(30, 65, self.width() - 46, 5)
        p.setPen(Qt.NoPen)
        if self.segments:
            gap = 5
            width = (track.width() - gap * (self.segments - 1)) / self.segments
            for i in range(self.segments):
                p.setBrush(accent if i + 1 == self.active else QColor("#2b3944"))
                p.drawRoundedRect(QRectF(track.x() + i * (width + gap), track.y(), width, 5), 2.5, 2.5)
        elif self.fraction is not None:
            p.setBrush(QColor("#2b3944"))
            p.drawRoundedRect(track, 2.5, 2.5)
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(track.x(), track.y(), max(5, track.width() * self.fraction), 5), 2.5, 2.5)
