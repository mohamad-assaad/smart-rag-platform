
import hashlib
import logging

from fastapi import HTTPException
from redis.exceptions import RedisError

from app.cache import get_redis_client

logger = logging.getLogger(__name__)

RATE_LIMIT_SCRIPT = """
local count = redis.call("INCR", KEYS[1])

if count == 1 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
end

local ttl = redis.call("TTL", KEYS[1])

if ttl < 0 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
    ttl = tonumber(ARGV[1])
end

return {count, ttl}
"""


def check_rate_limit(
    action: str,
    identifier: str,
    limit: int,
    window_seconds: int,
) -> None:

    if limit <= 0 or window_seconds <= 0:
        raise ValueError("Invalid rate limit configuration.")

    identity_hash = hashlib.sha256(
        identifier.encode("utf-8")
    ).hexdigest()

    key = f"smart-rag:rate-limit:{action}:{identity_hash}"

    try:
        redis_client = get_redis_client()

        count, ttl = redis_client.eval(
            RATE_LIMIT_SCRIPT,
            1,
            key,
            window_seconds,
        )

    except RedisError:
        logger.error("Rate limiter Redis operation failed.")

        raise HTTPException(
            status_code=503,
            detail="Service temporarily unavailable. Please try again.",
        )

    if int(count) > limit:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please try again later.",
            headers={
                "Retry-After": str(max(1, int(ttl)))
            },
        )
