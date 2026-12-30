"""Windows notification-area icon and low-battery balloon."""

from threading import Event, Thread
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageFont
import pystray
from pystray import Menu, MenuItem

from .alerts import LowBatteryAlert
from .autostart import is_autostart_enabled, set_autostart
from .battery import format_duration
from .monitor import MouseMonitor


def _icon_font(label):
    """Largest bold font whose label still fits the 64 px icon."""
    for name in ("arialbd.ttf", "segoeuib.ttf", "bahnschrift.ttf"):
        try:
            for size in range(60, 20, -2):
                font = ImageFont.truetype(name, size)
                left, top, right, bottom = font.getbbox(label)
                if right - left <= 60 and bottom - top <= 52:
                    return font
        except OSError:
            continue
    return ImageFont.load_default()


def create_battery_icon(percent: Optional[int], charging: bool = False) -> Image.Image:
    """Windows shows this at 16-24 px, so the number takes all the space."""
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if charging:
        color = "#7FD4FF"
    elif percent is None:
        color = "#A9B6C2"
    elif percent <= 10:
        color = "#FF6B5E"
    elif percent <= 20:
        color = "#FFB84D"
    else:
        color = "#5CF2A0"
    draw.rounded_rectangle((0, 0, 63, 63), radius=12, fill="#0B1218")
    if charging and percent is None:
        draw.polygon([(36, 4), (12, 37), (29, 37), (24, 60), (52, 25), (35, 25)], fill=color)
        return image
    label = "–" if percent is None else str(percent)
    font = _icon_font(label)
    left, top, right, bottom = draw.textbbox((0, 0), label, font=font)
    height = 56 if percent is not None else 64
    draw.text(((64 - right - left) / 2, (height - bottom - top) / 2), label, font=font, fill=color)
    if percent is not None:
        draw.rounded_rectangle((5, 56, 58, 60), radius=2, fill="#33424E")
        draw.rounded_rectangle((5, 56, 5 + max(4, round(53 * percent / 100)), 60), radius=2, fill=color)
    return image


def describe(state):
    """Tooltip for the notification-area icon (Windows allows 127 characters)."""
    if not state.connected:
        return "OpenShark · mouse desconectado"
    name = f"Attack Shark {state.model}" if state.model else state.name
    if state.level is None:
        return f"{name} · {'carregando' if state.charging else 'bateria sem leitura'}"
    text = f"{name} · {'≈' if state.approximate else ''}{state.level}%"
    if state.full:
        text += " · carga completa"
    elif state.charging:
        text += " · carregando"
    if state.remaining_seconds:
        text += (f"\n{format_duration(state.remaining_seconds / 3600)} "
                 f"{'para completar' if state.charging else 'de uso restante'}")
    return text[:127]


class TrayService:
    def __init__(self, monitor: MouseMonitor, on_show: Callable[[], None],
                 on_exit: Callable[[], None]):
        self.monitor = monitor
        self.on_show = on_show
        self.on_exit = on_exit
        self.icon: Optional[pystray.Icon] = None
        self._stop = Event()
        self._icon_thread: Optional[Thread] = None
        self._refresh_thread: Optional[Thread] = None
        self._alert = LowBatteryAlert()

    def start(self):
        if self._icon_thread and self._icon_thread.is_alive():
            return
        self._stop.clear()
        self._icon_thread = Thread(target=self._run_icon, daemon=True)
        self._refresh_thread = Thread(target=self._refresh, daemon=True)
        self._icon_thread.start()
        self._refresh_thread.start()

    def stop(self):
        self._stop.set()
        if self.icon:
            self.icon.stop()
        for thread in (self._refresh_thread, self._icon_thread):
            if thread and thread.is_alive():
                thread.join(timeout=2)
        self.icon = None

    def set_enabled(self, enabled: bool):
        if enabled:
            self.start()
        else:
            self.stop()

    def _run_icon(self):
        menu = Menu(
            MenuItem("Abrir OpenShark", lambda icon, item: self.on_show(), default=True),
            Menu.SEPARATOR,
            MenuItem("Iniciar com o Windows", self._toggle_autostart,
                     checked=lambda item: is_autostart_enabled()),
            Menu.SEPARATOR,
            MenuItem("Sair", lambda icon, item: self.on_exit()),
        )
        self.icon = pystray.Icon("OpenShark", create_battery_icon(None),
                                 "OpenShark · procurando mouse", menu)
        self.icon.run()

    def _toggle_autostart(self, icon, item):
        set_autostart(not is_autostart_enabled())

    def _refresh(self):
        previous = (None, None)
        while not self._stop.wait(0.5):
            if not self.icon or not self.icon.visible:
                continue
            state = self.monitor.snapshot()
            level = state.level if state.connected else None
            face, title = (level, bool(state.charging)), describe(state)
            try:
                if face != previous[0]:
                    self.icon.icon = create_battery_icon(*face)
                if title != previous[1]:
                    self.icon.title = title
                previous = (face, title)
            except Exception as exc:  # Explorer restarting; retried next round
                print(f"[OpenShark] Ícone da bandeja indisponível: {exc}")
            if self._alert.should_notify(state):
                try:
                    self.icon.notify(
                        f"{state.name} está com {state.percent}% de bateria. Conecte o cabo para recarregar.",
                        "Bateria baixa · OpenShark",
                    )
                except Exception as exc:
                    print(f"[OpenShark] Notificação indisponível: {exc}")
