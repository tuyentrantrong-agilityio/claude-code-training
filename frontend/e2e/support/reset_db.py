"""Drop every schema in the E2E database so each run starts from nothing."""

import asyncio
import os

import asyncpg
from sqlalchemy.engine import make_url


async def main() -> None:
    url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
    if not (url.database or "").endswith("_e2e"):
        raise SystemExit(f"refusing to reset {url.database!r}: the name must end in _e2e")
    conn = await asyncpg.connect(url.render_as_string(hide_password=False))
    try:
        for row in await conn.fetch("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'org\\_%'"):
            await conn.execute(f'DROP SCHEMA "{row["nspname"]}" CASCADE')
        await conn.execute("DROP SCHEMA public CASCADE")
        await conn.execute("CREATE SCHEMA public")
    finally:
        await conn.close()


asyncio.run(main())
