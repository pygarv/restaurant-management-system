"""Command line tools: python -m app.cli <command>."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import select

from app.core import identity
from app.core.models import Outlet
from app.db import get_sessionmaker, reset_engine


async def init_outlet(args: argparse.Namespace) -> None:
    async with get_sessionmaker()() as session:
        await identity.ensure_default_roles(session)
        outlet = await session.scalar(select(Outlet).where(Outlet.code == args.code.upper()))
        if outlet is None:
            outlet = await identity.create_outlet(
                session, code=args.code, name=args.name, gstin=args.gstin
            )
        await identity.create_user(
            session,
            name=args.owner_name,
            role="owner",
            outlet_ids=[outlet.id],
            email=args.owner_email,
            password=args.owner_password,
        )
        await session.commit()
        print(f"outlet {outlet.code} ({outlet.id}) ready, owner {args.owner_email} created")


async def create_user(args: argparse.Namespace) -> None:
    async with get_sessionmaker()() as session:
        outlet = await session.scalar(select(Outlet).where(Outlet.code == args.outlet.upper()))
        if outlet is None:
            sys.exit(f"no outlet with code {args.outlet}")
        user = await identity.create_user(
            session,
            name=args.name,
            role=args.role,
            outlet_ids=[outlet.id],
            email=args.email,
            phone=args.phone,
            password=args.password,
            pin=args.pin,
        )
        await session.commit()
        print(f"user {user.id} created")


async def seed_demo(args: argparse.Namespace) -> None:
    import httpx

    from app.main import app
    from app.seed import DEMO_PASSWORD, STAFF
    from app.seed import seed_demo as run_seed

    if args.if_empty:
        async with get_sessionmaker()() as session:
            if await session.scalar(select(Outlet.id).limit(1)) is not None:
                print("an outlet already exists, skipping the demo seed")
                return
    await init_outlet(
        argparse.Namespace(
            code=args.code,
            name=args.name,
            gstin=args.gstin,
            owner_name="Owner",
            owner_email=args.owner_email,
            owner_password=args.owner_password,
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://seed"
    ) as client:
        login = await client.post(
            "/api/v1/auth/login",
            json={"identifier": args.owner_email, "password": args.owner_password},
        )
        if login.status_code != 200:
            sys.exit(f"could not sign in as the owner: {login.text}")
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        try:
            report = await run_seed(client, headers, staff_password=args.staff_password)
        except RuntimeError as exc:
            sys.exit(str(exc))
    print("demo data created:", ", ".join(f"{n} {k}" for k, n in report.items()))
    shown = "set by --staff-password" if args.staff_password != DEMO_PASSWORD else DEMO_PASSWORD
    print(f"staff sign in with their email and the password {shown}")
    for name, role, email, pin, *_ in STAFF:
        print(f"  {role:8} {name:14} {email}  PIN {pin}")


def dump_openapi(args: argparse.Namespace) -> None:
    from app.main import app

    Path(args.path).write_text(json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n")
    print(f"wrote {args.path}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init-outlet", help="create an outlet, the default roles and an owner")
    p.add_argument("--code", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--gstin")
    p.add_argument("--owner-name", default="Owner")
    p.add_argument("--owner-email", required=True)
    p.add_argument("--owner-password", required=True)
    p.set_defaults(run=init_outlet)

    p = sub.add_parser("create-user", help="add a staff account to an outlet")
    p.add_argument("--outlet", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--role", required=True)
    p.add_argument("--email")
    p.add_argument("--phone")
    p.add_argument("--password")
    p.add_argument("--pin")
    p.set_defaults(run=create_user)

    p = sub.add_parser("seed-demo", help="create the Tadka House demo outlet with sample data")
    p.add_argument("--code", default="TADKA")
    p.add_argument("--name", default="Tadka House")
    p.add_argument("--gstin", default="07AAACT1234A1Z5")
    p.add_argument("--owner-email", default="owner@tadkahouse.example")
    p.add_argument("--owner-password", default="Owner@1234")
    p.add_argument("--staff-password", default="Demo@1234", help="password for the demo staff")
    p.add_argument("--if-empty", action="store_true", help="do nothing if any outlet exists")
    p.set_defaults(run=seed_demo)

    p = sub.add_parser("dump-openapi", help="write the OpenAPI schema to a file")
    p.add_argument("path")
    p.set_defaults(run=dump_openapi, sync=True)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if getattr(args, "sync", False):
        args.run(args)
        return

    async def _go() -> None:
        try:
            await args.run(args)
        finally:
            await reset_engine()

    asyncio.run(_go())


if __name__ == "__main__":
    main()
