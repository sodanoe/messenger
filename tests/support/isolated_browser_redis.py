"""Only allow explicit non-default loopback counters to be reset by browser QA."""
import os
from urllib.parse import urlparse


def require_disposable_redis_url() -> str:
    redis_url=os.environ.get("REDIS_URL","")
    urls=[urlparse(os.environ.get(key,"")) for key in ("BASE_URL","WEB_URL")]
    redis=urlparse(redis_url)
    local=("127.0.0.1","localhost")
    if (redis.hostname not in local or redis.port is None or redis.port==6379
        or any(url.hostname not in local or url.port is None or url.port in (80,443,8000,5173) for url in urls)):
        raise SystemExit("Counter reset requires explicit disposable loopback API, WEB and non-default Redis ports")
    return redis_url


def reset_message_write_counter(user_id: int) -> None:
    from redis import Redis

    if type(user_id) is not int or user_id<=0:
        raise ValueError("Expected disposable fixture account ID")
    with Redis.from_url(require_disposable_redis_url(),socket_timeout=3) as client:
        client.delete(f"message:write:{user_id}")


def exhaust_message_write_counter(user_id: int) -> None:
    from redis import Redis

    if type(user_id) is not int or user_id<=0:
        raise ValueError("Expected disposable fixture account ID")
    with Redis.from_url(require_disposable_redis_url(),socket_timeout=3) as client:
        client.set(f"message:write:{user_id}",100000,ex=60)
