"""Battery history: 1% estimate between hardware steps and learned averages.

R1 and X6 only report the charge in steps of 10%; X11 reports every 1%. For the
stepped models the value shown between two reports is an estimate that moves at
the charge or discharge rate. While discharging it never leaves the reported
step; the R1 freezes its level on the cable, so a charge is followed by time.
"""

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import tempfile
import time
from typing import Optional


# Advertised (hours of use, hours to charge), used until this mouse is measured.
# R1 and X11: 300 mAh, 65 h, about 2 h and 2-3 h. X6: 200 h, 2-3 h.
NOMINAL_HOURS = {"R1": (65.0, 2.0), "X11": (65.0, 2.5), "X6": (200.0, 2.5)}
MODES = ("discharge", "charge")
# Full-cycle durations outside these limits are measurement errors.
PLAUSIBLE_HOURS = {"discharge": (2.0, 1000.0), "charge": (0.3, 24.0)}
MAX_GAP = 600           # longer silence means PC off or mouse asleep, not use
REVERSAL_HOLD = 600     # voltage wobble must last this long to be believed
MAX_SAMPLE_POINTS = 300  # keep about three full cycles
SAVE_INTERVAL = 60


@dataclass(frozen=True)
class BatteryReading:
    estimate: int
    approximate: bool
    discharge_hours: float
    charge_hours: float
    discharge_measured: bool
    charge_measured: bool
    remaining_seconds: Optional[float]


def format_duration(hours):
    """Portuguese short duration: '45 min', '1 h 58 min', '52 h'."""
    minutes = max(1, round(hours * 60))
    if minutes < 60:
        return f"{minutes} min"
    if minutes >= 600:
        return f"{round(minutes / 60)} h"
    whole, rest = divmod(minutes, 60)
    return f"{whole} h {rest:02d} min" if rest else f"{whole} h"


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


class BatteryTracker:
    def __init__(self, path=None):
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "OpenShark"
        self.path = Path(path) if path else base / "battery.json"
        self._records = {}
        self._saved_at = 0.0
        self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for key, saved in data["devices"].items():
                record = self._new_record()
                if (all(_number(saved[k]) for k in ("raw", "value", "last"))
                        and 0 <= saved["raw"] <= 100 and saved["mode"] in MODES):
                    record.update({k: saved[k] for k in ("raw", "value", "last", "mode")})
                for mode in MODES:
                    record["samples"][mode] = [
                        [points, seconds] for points, seconds in saved["samples"][mode]
                        if _number(points) and _number(seconds) and self._plausible(mode, points, seconds)]
                self._records[key] = record
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # a damaged history only means measuring again

    def save(self):
        fields = ("raw", "value", "last", "mode", "samples")
        data = {"version": 1, "devices": {
            key: {k: record[k] for k in fields} for key, record in self._records.items()}}
        temp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(prefix="battery-", suffix=".tmp", dir=self.path.parent)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(data, stream)
            os.replace(temp, self.path)
        except OSError:
            if temp and os.path.exists(temp):
                os.unlink(temp)

    @staticmethod
    def _new_record():
        return {"raw": None, "value": None, "last": None, "mode": None,
                "samples": {"discharge": [], "charge": []},
                # The fields below describe only what this run watched.
                "level_seconds": 0.0, "whole_level": False, "reversal_since": None,
                "session_start": None, "session_seconds": 0.0, "session_learned": False}

    @staticmethod
    def _plausible(mode, points, seconds):
        if points <= 0 or seconds <= 0:
            return False
        low, high = PLAUSIBLE_HOURS[mode]
        return low <= seconds / 3600 * 100 / points <= high

    def _learn(self, record, mode, points, seconds):
        if not self._plausible(mode, points, seconds):
            return
        samples = record["samples"][mode]
        samples.append([points, seconds])
        while len(samples) > 1 and sum(s[0] for s in samples) > MAX_SAMPLE_POINTS:
            samples.pop(0)
        record["session_learned"] = True

    @staticmethod
    def _measured_hours(record, mode):
        """Average hours for a full cycle, or None before 10% was measured."""
        points = sum(s[0] for s in record["samples"][mode])
        if points < 10:
            return None
        return sum(s[1] for s in record["samples"][mode]) / 3600 * 100 / points

    def _begin(self, record, raw, mode):
        record.update(raw=raw, mode=mode, level_seconds=0.0, whole_level=False,
                      reversal_since=None, session_start=raw, session_seconds=0.0,
                      session_learned=False)

    def update(self, key, raw, charging, step=1, full=False, now=None):
        """Register one hardware reading and return what the UI should show."""
        now = time.time() if now is None else now
        record = self._records.setdefault(key, self._new_record())
        mode = "charge" if charging else "discharge"
        direction = 1 if charging else -1
        gap = now - record["last"] if record["last"] is not None else -1
        seen = 0 <= gap <= MAX_GAP
        elapsed = gap if seen else 0.0
        previous_raw = record["raw"]

        if previous_raw is None:
            record["value"] = float(raw)
            self._begin(record, raw, mode)
        elif mode != record["mode"]:
            # Some firmwares freeze the level while charging, so a charge may
            # only be measurable from its start and the first reading after it.
            gained = raw - (record["session_start"] or raw)
            if (record["mode"] == "charge" and not record["session_learned"]
                    and raw < 100 and gained >= max(10, 2 * step)):
                self._learn(record, "charge", gained, record["session_seconds"])
            if raw != previous_raw:
                record["value"] = float(raw)
            self._begin(record, raw, mode)
            elapsed = 0.0
        else:
            if not seen:
                record["whole_level"] = False
            record["level_seconds"] += elapsed
            record["session_seconds"] += elapsed
            change = (raw - previous_raw) * direction
            if change > 0:
                if record["whole_level"]:
                    self._learn(record, mode, change, record["level_seconds"])
                record["value"] = (max if charging else min)(record["value"], float(raw))
                record.update(raw=raw, level_seconds=0.0, whole_level=seen, reversal_since=None)
                elapsed = 0.0
            elif change < 0:
                if record["reversal_since"] is None:
                    record["reversal_since"] = now
                if (not seen or -change > max(step, 4)
                        or now - record["reversal_since"] >= REVERSAL_HOLD):
                    record["value"] = float(raw)
                    self._begin(record, raw, mode)
            else:
                record["reversal_since"] = None

        if full and charging:
            if not record["session_learned"] and record["session_start"] is not None:
                gained = 100 - record["session_start"]
                if gained >= max(10, 2 * step):
                    self._learn(record, "charge", gained, record["session_seconds"])
            record["session_learned"] = True  # time spent full is not charging

        level = record["raw"]
        measured = {m: self._measured_hours(record, m) for m in MODES}
        nominal = dict(zip(MODES, NOMINAL_HOURS.get(key, NOMINAL_HOURS["R1"])))
        hours = {m: measured[m] or nominal[m] for m in MODES}
        rate = 100 / (hours[mode] * 3600)
        if step <= 1 or full or (charging and level >= 100):
            record["value"] = float(level)
        else:
            value = record["value"] + direction * rate * elapsed
            low, high = level - step + 1, level + step - 1
            if charging:
                record["value"] = min(max(value, low), 99.0)  # only "full" is 100
            else:
                record["value"] = max(min(value, high, 100.0), low, 1.0)
        record["last"] = now
        if level != previous_raw or not 0 <= now - self._saved_at < SAVE_INTERVAL:
            self._saved_at = now
            self.save()

        # Round in the direction of travel so a new step is shown exactly.
        value = record["value"]
        estimate = math.floor(value + 1e-6) if charging else math.ceil(value - 1e-6)
        remaining = None
        if not full and not (charging and value >= 99):
            remaining = ((100 - value) if charging else value) / rate
        return BatteryReading(
            estimate=estimate, approximate=step > 1 and estimate != level,
            discharge_hours=hours["discharge"], charge_hours=hours["charge"],
            discharge_measured=measured["discharge"] is not None,
            charge_measured=measured["charge"] is not None,
            remaining_seconds=remaining or None)
