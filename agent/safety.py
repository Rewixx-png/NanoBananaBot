"""Loop safety hooks — debounce and per-tool rate limiting."""

import hashlib
from collections import deque
from typing import Optional

from settings import settings


class _DebounceHook:
    """Prevents the agent from repeating identical tool calls in a loop."""

    def __init__(
        self,
        window: int = settings.agent.debounce_window,
        max_repeats: int = settings.agent.debounce_max_repeats,
    ):
        self._win: deque[str] = deque(maxlen=window)
        self._max = max_repeats

    def check(self, name: str, args: dict) -> Optional[str]:
        fp = hashlib.md5(f"{name}:{sorted(args.items())}".encode()).hexdigest()
        if sum(1 for f in self._win if f == fp) >= self._max:
            return (
                f"LOOP: '{name}' called with same args {self._max}+ times. "
                "Change your approach."
            )
        self._win.append(fp)
        return None


class _ToolBudget:
    """Per-tool rate limiting — prevents tool spam within a single agent session."""

    LIMITS = settings.agent.tool_budgets

    def __init__(self):
        self._counts: dict[str, int] = {}

    def charge(self, name: str) -> Optional[str]:
        limit = self.LIMITS.get(name, 20)
        count = self._counts.get(name, 0) + 1
        self._counts[name] = count
        if count > limit:
            return f"BUDGET: '{name}' exceeded limit {limit}."
        return None
