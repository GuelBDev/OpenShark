"""Persistent first-run and background-behaviour preferences."""

import json
import os
from pathlib import Path


SETTINGS = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "OpenShark" / "preferences.json"
DEFAULTS = {
    "onboarding_complete": False,
    "start_with_windows": False,
    "battery_in_taskbar": False,
    "dpi_notice": True,
    "battery_notice_step": 10,
}
BATTERY_NOTICE_STEPS = (0, 5, 10)  # 0 turns the notice off


def load():
    try:
        saved = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    result = {**DEFAULTS, **{key: saved[key] for key, default in DEFAULTS.items()
                             if type(saved.get(key)) is type(default)}}
    if result["battery_notice_step"] not in BATTERY_NOTICE_STEPS:
        result["battery_notice_step"] = DEFAULTS["battery_notice_step"]
    return result


def save(values):
    result = {**DEFAULTS, **values}
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
