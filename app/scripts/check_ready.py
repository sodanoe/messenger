"""Run on the candidate image after migration, before switching production."""
import asyncio
import sys

from app.core.database import engine
from app.core.redis_client import close_redis
from app.routers.health import check_dependencies, SchemaCompatibilityError


async def main():
    try:
        await asyncio.wait_for(check_dependencies(full_totp=True, full_rich=True), timeout=60)
    finally:
        await close_redis()
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except SchemaCompatibilityError:
        sys.exit("Candidate readiness failed: incompatible schema. Keep API/web stopped; use the matching image and migration or a reviewed offline rollback.")
    except Exception as error:
        sys.exit(f"Candidate readiness failed ({type(error).__name__})")
