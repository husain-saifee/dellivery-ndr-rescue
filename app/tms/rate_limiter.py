from __future__ import annotations

import asyncio
import hashlib
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class _KeyWindowState:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    timestamps: deque[float] = field(default_factory=deque)
    paused_until: float = 0.0


class PerKeyRateLimiter:
    """Per-API-key strict rolling sliding-window rate limiter with global 429 pause."""

    def __init__(
        self,
        max_requests: int = 28,
        window_seconds: float = 60.0,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self.max_requests = max_requests
        self.window_seconds = float(window_seconds)
        self._clock = clock or time.monotonic
        self._states: dict[str, _KeyWindowState] = {}

    @staticmethod
    def hash_key(api_key: str) -> str:
        return hashlib.sha256(api_key.encode("utf-8")).hexdigest()

    def _get_state(self, api_key: str) -> _KeyWindowState:
        key_hash = self.hash_key(api_key)
        state = self._states.get(key_hash)
        if state is None:
            state = _KeyWindowState()
            self._states[key_hash] = state
        return state

    def get_paused_until(self, api_key: str) -> float:
        return self._get_state(api_key).paused_until

    async def notify_rate_limit(self, api_key: str, retry_after_seconds: float) -> None:
        """Pause all concurrent coroutines sharing this API key until Retry-After elapses."""
        state = self._get_state(api_key)
        delay = max(0.0, float(retry_after_seconds))
        async with state.lock:
            target = self._clock() + delay
            if target > state.paused_until:
                state.paused_until = target

    async def acquire(self, api_key: str) -> None:
        """Wait until both shared pause and rolling window permit one request."""
        state = self._get_state(api_key)
        while True:
            sleep_for = 0.0
            async with state.lock:
                now = self._clock()

                if now < state.paused_until:
                    sleep_for = state.paused_until - now
                else:
                    cutoff = now - self.window_seconds
                    while state.timestamps and state.timestamps[0] <= cutoff:
                        state.timestamps.popleft()

                    if len(state.timestamps) < self.max_requests:
                        state.timestamps.append(now)
                        return

                    oldest = state.timestamps[0]
                    sleep_for = max((oldest + self.window_seconds) - now, 0.001)

            await asyncio.sleep(sleep_for)
