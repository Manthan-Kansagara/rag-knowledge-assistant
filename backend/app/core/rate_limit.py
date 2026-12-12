import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

from app.core.errors import AppError


class SlidingWindowRateLimiter:
    """Thread-safe in-process sliding-window rate limiter (per-process; Redis comes in Phase 2)."""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        """Record an attempt for key or raise 429 if limit is exceeded."""
        now = self._clock()
        cutoff = now - self._window_seconds

        with self._lock:
            timestamps = self._events[key]
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= self._max_requests:
                raise AppError(
                    status_code=429,
                    code="RATE_LIMIT_EXCEEDED",
                    message="Too many requests. Please try again later.",
                )

            timestamps.append(now)

    def reset(self) -> None:
        """Clear all recorded rate-limit windows (useful in tests)."""
        with self._lock:
            self._events.clear()
