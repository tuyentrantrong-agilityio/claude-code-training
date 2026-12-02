import argparse
import asyncio

from app.core.settings import get_settings
from app.db.demo import DemoError, seed_demo
from app.db.migrate import upgrade_public
from app.db.orgs import create_organization, migrate_all_orgs, seed_organization
from app.db.session import get_engine


async def _migrate() -> None:
    await asyncio.to_thread(upgrade_public)
    schemas = await migrate_all_orgs()
    print(f"migrated public and {len(schemas)} org schema(s)")


async def _create_org(name: str) -> None:
    org = await create_organization(name)
    print(f"created organization {org.name!r} in schema {org.schema_name}")


async def _seed(org: str, owner_email: str, owner_name: str) -> None:
    result = await seed_organization(org, owner_email, owner_name)
    action = "created" if result.created_org else "found"
    print(f"{action} organization {result.organization.name!r}")
    print(f"owner invite for {owner_email}: {result.invite_status}")


async def _seed_demo(org: str, owner_email: str, owner_name: str) -> int:
    try:
        result = await seed_demo(org, owner_email, owner_name)
    except DemoError as exc:
        print(f"seed-demo: {exc}")
        return 1
    if result.skipped:
        print(f"organization {org!r} already has meetings or documents: nothing was changed.")
        print("To start over, run seed-demo with a new --org name.")
    else:
        print(f"created demo organization {org!r} with {result.users} people")
        print(f"meetings: {result.meetings} ({result.ready} ready, {result.incomplete} incomplete)")
        print(f"documents: {result.documents} ready for Ask")
        print(f"follow-ups: {result.follow_ups} ({result.follow_ups_done} done)")
    print()
    print(f"Sign in with: {result.owner_email}")
    print("Next steps:")
    print("  1. Put DEV_LOGIN_ENABLED=true in .env (APP_ENV must stay development).")
    print("  2. Start the API:      uv run fastapi dev app/main.py")
    print("  3. Start the worker:   uv run python -m app.jobs.worker   (needed for Retry)")
    print("  4. Start the frontend: cd ../frontend && npm run dev")
    print(f"  5. Open {get_settings().frontend_url} and use Developer sign-in.")
    return 0


async def _run(args: argparse.Namespace) -> int:
    try:
        if args.command == "migrate":
            await _migrate()
        elif args.command == "seed":
            await _seed(args.org, args.owner_email, args.owner_name)
        elif args.command == "seed-demo":
            return await _seed_demo(args.org, args.owner_email, args.owner_name)
        else:
            await _create_org(args.name)
    finally:
        await get_engine().dispose()
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.db.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="upgrade public, then every org schema")
    create = sub.add_parser("create-org", help="create an organization and its schema")
    create.add_argument("name")
    seed = sub.add_parser("seed", help="create an organization and a pending owner invite")
    seed.add_argument("--org", required=True)
    seed.add_argument("--owner-email", required=True)
    seed.add_argument("--owner-name", required=True)
    demo = sub.add_parser(
        "seed-demo", help="create a demo organization with meetings and documents (fake AI)"
    )
    demo.add_argument("--org", default="Demo Team")
    demo.add_argument("--owner-email", default="demo@recapz.local")
    demo.add_argument("--owner-name", default="Demo Owner")
    code = asyncio.run(_run(parser.parse_args(argv)))
    if code:
        raise SystemExit(code)


if __name__ == "__main__":
    main()
