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
