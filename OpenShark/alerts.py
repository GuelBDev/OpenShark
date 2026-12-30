"""Battery alert policies, independent from how the notice is displayed."""


class LowBatteryAlert:
    def __init__(self, threshold=10):
        self.threshold = threshold
        self._alerted_device = None

    def should_notify(self, state):
        if not state.connected or state.percent is None:
            return False
        # The same mouse changes PID between cable and receiver.
        key = state.model or state.model_code
        if state.charging or state.percent > self.threshold:
            if self._alerted_device == key:
                self._alerted_device = None
            return False
        if self._alerted_device == key:
            return False
        self._alerted_device = key
        return True


class BatteryStepAlert:
    """Fires each time the battery falls through a multiple of the step."""

    def __init__(self):
        self._previous = None

    def should_notify(self, state, step):
        key = state.model or state.model_code
        if not state.connected or state.level is None or state.charging or not step:
            self._previous = None
            return False
        previous, self._previous = self._previous, (key, step, state.level)
        if previous is None or previous[:2] != (key, step) or state.level >= previous[2]:
            return False
        # 51 -> 50 crosses 50; 50 -> 49 does not cross anything again.
        return -(-previous[2] // step) > -(-state.level // step)
