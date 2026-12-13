import threading
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Any

from redis import Redis
from redis.exceptions import RedisError

from app.core.errors import AppError
from app.core.logging import get_logger

logger = get_logger("app.rate_limit")


class SlidingWindowRateLimiter:
    """Sliding-window rate limiter supporting Redis in multi-worker mode with local fallback."""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: int,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        redis_url: str = "",
        redis_client: Any | None = None,
    ) -> None:
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._clock = clock
        self._wall_clock = wall_clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._redis: Any | None = redis_client
        if self._redis is None and redis_url.strip():
            self._redis = Redis.from_url(redis_url.strip(), decode_responses=True)

    def _check_redis(self, key: str) -> bool:
        if self._redis is None:
            return False
        now_ms = int(self._wall_clock() * 1000)
        cutoff_ms = now_ms - (self._window_seconds * 1000)
        redis_key = f"rag:rl:{key}"
        member = f"{now_ms}:{uuid.uuid4().hex[:8]}"

        try:
            pipe = self._redis.pipeline()
            pipe.zremrangebyscore(redis_key, 0, cutoff_ms)
            pipe.zcard(redis_key)
            _, current_count = pipe.execute()
            if int(current_count) >= self._max_requests:
                raise AppError(
                    status_code=429,
                    code="RATE_LIMIT_EXCEEDED",
                    message="Too many requests. Please try again later.",
                )
            write_pipe = self._redis.pipeline()
            write_pipe.zadd(redis_key, {member: now_ms})
            write_pipe.expire(redis_key, self._window_seconds + 1)
            write_pipe.execute()
            return True
        except AppError:
            raise
        except RedisError as exc:
            logger.warning("redis_rate_limit_fallback err=%s", type(exc).__name__)
            return False

    def check(self, key: str) -> None:
        """Record an attempt for key or raise 429 if limit is exceeded."""
        if self._check_redis(key):
            return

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
        """Clear all recorded in-process rate-limit windows (useful in tests)."""
        with self._lock:
            self._events.clear()
