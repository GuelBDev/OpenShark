"""Attack Shark wireless battery monitor and acknowledged HID feature writes.

The receiver and the cable interface emit 03 <model> 40 <power> <level>. The
level is a 0..10 step on R1/X6 and a direct percentage on X11; power is 3 while
charging and 2 once full.
"""

from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import hashlib
from threading import Event, Lock, Thread
from queue import Empty, Queue
import time
from typing import Optional

import hid

from .battery import BatteryTracker

WIRED_IDS = {(0x1D57, 0xFA55), (0x1D57, 0xFA61)}  # X11 cable; R1/X6 cable
KNOWN_IDS = WIRED_IDS | {(0x1D57, 0xFA60), (0x1D57, 0xFA62), (0x1D57, 0xFA65)}
EVENT_USAGE_PAGE = 0x000A
COMMAND_USAGE_PAGE = 0x000B
MODEL_NAMES = {0x10: "Attack Shark R1", 0x55: "Attack Shark X11",
               0x85: "Attack Shark X6"}
STATUS_FULL = 0x02
STATUS_CHARGING = 0x03
CARRY_SECONDS = 15  # keep the last battery while switching cable <-> receiver


@dataclass(frozen=True)
class BatteryState:
    connected: bool = False
    wired: bool = False
    name: str = "Nenhum mouse conectado"
    vid: Optional[int] = None
    pid: Optional[int] = None
    model_code: Optional[int] = None
    percent: Optional[int] = None
    charging: Optional[bool] = None
    last_seen: Optional[float] = None
    model: Optional[str] = None
    active_stage: Optional[int] = None
    stage_event: int = 0
    estimate: Optional[int] = None
    approximate: bool = False
    full: bool = False
    discharge_hours: Optional[float] = None
    charge_hours: Optional[float] = None
    discharge_measured: bool = False
    charge_measured: bool = False
    remaining_seconds: Optional[float] = None

    @property
    def level(self):
        """Percentage to show: the 1% estimate when there is one."""
        return self.percent if self.estimate is None else self.estimate


def parse_stage_event(raw):
    if len(raw) >= 5 and raw[0] == 3 and raw[2] == 0x10 and 1 <= raw[3] <= 6:
        return raw[3]
    return None


def identify_model(descriptors, code=None):
    if code == 0x55:
        return "X11"
    if code == 0x85:
        return "X6"
    names = " ".join(str(d.get("product_string") or "") for d in descriptors).lower()
    if "x11" in names:
        return "X11"
    if "x6" in names:
        return "X6"
    if "r1" in names:
        return "R1"
    return None


def parse_battery_event(raw):
    """Return (model_code, percent, charging) for documented status shapes."""
    if len(raw) < 5 or raw[0] != 0x03 or raw[2] != 0x40:
        return None
    model, sub, level = raw[1], raw[3], raw[4]
    charging = sub == STATUS_CHARGING
    if model in (0x10, 0x85) and sub in (0x01, STATUS_FULL, STATUS_CHARGING) and 1 <= level <= 10:
        return model, min(100, level * 10), charging
    if model == 0x55 and 1 <= level <= 100:
        return model, 100 if sub == STATUS_FULL else level, charging
    return None


def parse_ack(raw):
    """Return (report_id, accepted) for 03 <model> 50 <status> <report>."""
    if len(raw) >= 5 and raw[0] == 3 and raw[2] == 0x50:
        return raw[4], raw[3] == 0
    return None


def is_wired(descriptor):
    return (descriptor.get("vendor_id"), descriptor.get("product_id")) in WIRED_IDS


def pick_candidate(descriptors):
    """Prefer the cable: while plugged in, the mouse stops using the receiver."""
    candidates = [d for d in descriptors if device_candidate(d)]
    return min(candidates, key=lambda d: not is_wired(d), default=None)


def device_candidate(descriptor):
    identity = (
        descriptor.get("vendor_id"), descriptor.get("product_id")
    )
    name = " ".join(
        str(descriptor.get(key) or "")
        for key in ("manufacturer_string", "product_string")
    ).lower()
    return (identity in KNOWN_IDS or "attack shark" in name) and descriptor.get(
        "usage_page"
    ) == EVENT_USAGE_PAGE


class MouseMonitor:
    def __init__(self, hid_module=hid, tracker=None):
        self._hid = hid_module
        self._state = BatteryState()
        self._lock = Lock()
        self._stop = Event()
        self._thread: Optional[Thread] = None
        self._write_lock = Lock()
        self._ack_lock = Lock()
        self._ack_expected = None
        self._ack_accepted = False
        self._ack_event = Event()
        self._stage_events = 0
        self._tracker = tracker or BatteryTracker()
        self._results = Queue()
        self._identity_path = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "OpenShark" / "devices.json"
        try:
            self._identities = json.loads(self._identity_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._identities = {}
        if not isinstance(self._identities, dict):
            self._identities = {}

    def _identify(self, descriptor, descriptors, code=None):
        key = hashlib.sha256(descriptor["path"]).hexdigest()
        model = identify_model(descriptors, code)
        if model:
            found = {key: model}
            receivers = [d for d in descriptors if device_candidate(d) and not is_wired(d)]
            if len(receivers) == 1:
                found[hashlib.sha256(receivers[0]["path"]).hexdigest()] = model
            # This runs on every battery report: touch the disk only for news.
            if any(self._identities.get(k) != v for k, v in found.items()):
                self._identities.update(found)
                try:
                    self._identity_path.parent.mkdir(parents=True, exist_ok=True)
                    self._identity_path.write_text(json.dumps(self._identities), encoding="utf-8")
                except OSError:
                    pass
        return model or self._identities.get(key)

    def snapshot(self) -> BatteryState:
        with self._lock:
            return self._state

    def poll_result(self):
        try:
            return self._results.get_nowait()
        except Empty:
            return None

    def apply(self, profile, section="all"):
        """Queue one application; UI reads (section, success, message) results."""
        from copy import deepcopy
        from .protocol import reports_for
        from .profiles import validate_profile
        profile = validate_profile(deepcopy(profile))
        reports = reports_for(profile, section)
        Thread(target=self._write_reports, args=(profile["model"], section, reports),
               name="OpenShark config", daemon=True).start()

    def _write_reports(self, model, section, reports):
        with self._write_lock:
            device = None
            try:
                state = self.snapshot()
                if not state.connected or state.vid is None:
                    raise RuntimeError("Mouse desconectado")
                if state.model and state.model != model:
                    raise RuntimeError(f"O perfil é do {model}, mas o mouse conectado é o {state.model}")
                descriptors = self._hid.enumerate()
                # A wired mouse can expose its command collection on a PID different
                # from the battery/event collection. Select the command interface that
                # belongs to the same physical mouse by matching the vendor first.
                candidates = [d for d in descriptors
                              if d.get("usage_page") == COMMAND_USAGE_PAGE
                              and d.get("vendor_id") == state.vid
                              and d.get("product_id") == state.pid]
                if not candidates and not state.wired and state.pid is not None:
                    candidates = [d for d in descriptors
                                  if d.get("usage_page") == COMMAND_USAGE_PAGE
                                  and d.get("vendor_id") == state.vid]
                if not candidates:
                    raise RuntimeError("Interface de configuração HID não encontrada")
                device = self._hid.device()
                device.open_path(candidates[0]["path"])
                for report in reports:
                    with self._ack_lock:
                        self._ack_event.clear()
                        self._ack_accepted = False
                        self._ack_expected = report[0]
                    count = device.send_feature_report(report)
                    if count != len(report):
                        raise RuntimeError(f"Falha na escrita HID para o relatório {report[0]:02X}")
                    if not state.wired and not self._ack_event.wait(1.5):
                        raise RuntimeError(f"Receptor não confirmou o relatório {report[0]:02X}")
                    time.sleep(0.04)  # by cable there may be no reply to wait for
                    with self._ack_lock:
                        if self._ack_event.is_set() and not self._ack_accepted:
                            raise RuntimeError(f"O mouse recusou o relatório {report[0]:02X}")
                        self._ack_expected = None
                message = ("Comando enviado pelo USB; confirme o efeito no mouse" if state.wired
                           else "Receptor confirmou os ajustes; confira o efeito no mouse")
                self._results.put((section, True, message))
            except Exception as exc:
                self._results.put((section, False, str(exc)))
            finally:
                with self._ack_lock:
                    self._ack_expected = None
                if device:
                    try:
                        device.close()
                    except Exception:
                        pass

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = Thread(target=self._run, name="OpenShark HID", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)

    def _set_state(self, state):
        with self._lock:
            self._state = state

    def _with_battery(self, state, code, percent, charging, full):
        """Attach one hardware reading plus the estimate and the averages."""
        step = 1 if code == 0x55 else 10
        reading = self._tracker.update(state.model or f"{code:02X}", percent,
                                       charging or (state.wired and not full), step, full)
        return replace(state, percent=percent, charging=charging or (state.wired and not full),
                       full=full, last_seen=time.time(), estimate=reading.estimate,
                       approximate=reading.approximate, discharge_hours=reading.discharge_hours,
                       charge_hours=reading.charge_hours,
                       discharge_measured=reading.discharge_measured,
                       charge_measured=reading.charge_measured,
                       remaining_seconds=reading.remaining_seconds)

    def _initial_state(self, descriptor, descriptors, previous):
        wired = is_wired(descriptor)
        name = descriptor.get("product_string") or "Attack Shark"
        if name.lower() == "2.4g wireless device":
            name = "Attack Shark · 2,4 GHz"
        state = BatteryState(connected=True, wired=wired, name=name,
                             vid=descriptor.get("vendor_id"), pid=descriptor.get("product_id"),
                             model=self._identify(descriptor, descriptors),
                             charging=True if wired else None)
        if previous.last_seen and 0 <= time.time() - previous.last_seen <= CARRY_SECONDS:
            state = replace(state, name=previous.name, model_code=previous.model_code,
                            model=state.model or previous.model, percent=previous.percent,
                            estimate=previous.estimate, approximate=previous.approximate,
                            discharge_hours=previous.discharge_hours,
                            charge_hours=previous.charge_hours,
                            discharge_measured=previous.discharge_measured,
                            charge_measured=previous.charge_measured, last_seen=previous.last_seen)
        return state

    def _handle(self, raw, state, descriptor, descriptors):
        """Return the state after one input report."""
        stage = parse_stage_event(raw)
        if stage is not None:
            # The counter survives reconnections, so no press looks repeated.
            self._stage_events += 1
            return replace(state, active_stage=stage, stage_event=self._stage_events,
                           model_code=raw[1], model=self._identify(descriptor, descriptors, raw[1]))
        ack = parse_ack(raw)
        if ack:
            with self._ack_lock:
                if ack[0] == self._ack_expected:
                    self._ack_accepted = ack[1]
                    self._ack_event.set()
            return state
        parsed = parse_battery_event(raw)
        if not parsed:
            return state
        code, percent, charging = parsed
        # X11 announces a false 100% right after connecting; wait for the next one.
        if code == 0x55 and percent == 100 and raw[3] == 0x01 and state.model_code is None:
            return replace(state, model_code=code)
        state = replace(state, name=MODEL_NAMES.get(code, state.name), model_code=code,
                        model=self._identify(descriptor, descriptors, code))
        return self._with_battery(state, code, percent, charging, raw[3] == STATUS_FULL)

    def _run(self):
        previous = BatteryState()
        while not self._stop.is_set():
            try:
                descriptors = self._hid.enumerate()
                descriptor = pick_candidate(descriptors)
            except Exception as exc:
                print(f"[OpenShark] Falha ao procurar HID: {exc}")
                descriptor = None
            if descriptor is None:
                self._set_state(BatteryState())
                self._stop.wait(2)
                continue

            device = None
            switching = False
            try:
                device = self._hid.device()
                device.open_path(descriptor["path"])
                state = self._initial_state(descriptor, descriptors, previous)
                self._set_state(state)
                next_presence_check = time.monotonic() + 2
                while not self._stop.is_set():
                    if time.monotonic() >= next_presence_check:
                        descriptors = self._hid.enumerate()
                        best = pick_candidate(descriptors)
                        if best is None or best["path"] != descriptor["path"]:
                            switching = best is not None  # cable plugged or removed
                            break
                        next_presence_check = time.monotonic() + 2
                    raw = device.read(64, 200)
                    if raw:
                        updated = self._handle(raw, state, descriptor, descriptors)
                        if updated != state:
                            state = updated
                            self._set_state(state)
            except Exception as exc:
                print(f"[OpenShark] Telemetria HID indisponível: {exc}")
            finally:
                previous = self.snapshot()
                if device:
                    try:
                        device.close()
                    except Exception:
                        pass
                if not switching:
                    self._set_state(BatteryState())
            if not switching:
                self._stop.wait(1)
        self._tracker.save()
