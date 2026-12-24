"""Thin CLI shell — argparse → the SDK / scenarios. Holds no logic of its own."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from . import cookbook as cb
from .client import Slim
from .config import ENV_FILE, api_key, gateway_url, load_env, save_key
from .scenarios import format_segment, run_transcript


def build_slim() -> Slim:
    load_env()
    key = api_key()
    if not key:
        print("ERROR: no API key — run `python -m vexa_slim login`, or set VEXA_API_KEY "
              "(or VEXA_BOT_API_KEY).", file=sys.stderr)
        sys.exit(2)
    return Slim(gateway_url(), key)


def parse_args(argv: "list[str] | None" = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="vexa_slim",
                                description="slim gateway-only client for the meetings control plane")
    sub = p.add_subparsers(dest="cmd", required=True)

    def meeting(name: str, help: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help)
        sp.add_argument("native")
        sp.add_argument("--platform", default="google_meet")
        return sp

    sp = sub.add_parser("login", help="bind or provision a user and save the key (once)")
    sp.add_argument("--api-key", help="bind an existing key")
    sp.add_argument("--email", help="provision a user with this email instead")
    sp.add_argument("--admin-api", default="http://localhost:18057", help="identity admin-api base")
    sp.add_argument("--admin-token", help="admin token (or ADMIN_API_TOKEN env)")

    sub.add_parser("whoami", help="the user the gateway resolves this key to")

    sp = meeting("run", "end-to-end live-transcript validation scenario")
    sp.add_argument("--seconds", type=float, default=45.0)
    sp.add_argument("--send-bot", metavar="MEET_URL", default=None,
                    help="POST /bots with this meeting url first")

    sp = meeting("watch", "follow a meeting's transcript")
    sp.add_argument("--seconds", type=float, default=30.0)

    meeting("transcript", "print a meeting's transcript as it stands")

    sp = meeting("send-bot", "put a bot in a meeting")
    sp.add_argument("--url", required=True)

    meeting("stop-bot", "remove the bot from a meeting")
    return p.parse_args(argv)


async def _login(args: argparse.Namespace) -> int:
    load_env()
    token = args.admin_token or os.environ.get("ADMIN_API_TOKEN")
    if args.api_key:
        slim = await cb.connect(gateway_url(), api_key=args.api_key)
    elif args.email and token:
        slim = await cb.connect(gateway_url(), email=args.email, admin_api=args.admin_api,
                                admin_token=token)
    else:
        print("login: pass --api-key KEY, or --email X with --admin-token T (or ADMIN_API_TOKEN env).",
              file=sys.stderr)
        return 2
    me = await cb.whoami(slim)
    save_key(slim._headers["X-API-Key"])
    print(f"logged in as {me.get('email') or me.get('user_id')} — key saved to {ENV_FILE}")
    return 0


async def _dispatch(args: argparse.Namespace, slim: Slim) -> int:
    if args.cmd == "whoami":
        print(json.dumps(await cb.whoami(slim)))
    elif args.cmd == "run":
        return await run_transcript(slim, args.native, platform=args.platform,
                                    seconds=args.seconds, send_bot_url=args.send_bot)
    elif args.cmd == "watch":
        segments = await slim.meetings.watch(args.native, seconds=args.seconds, platform=args.platform,
                                             on_segment=lambda s: print(format_segment(s)))
        print(f"{len(segments)} segments")
    elif args.cmd == "transcript":
        for seg in await cb.read_transcript(slim, args.native, platform=args.platform):
            print(f"{seg.get('speaker') or '?'}: {seg.get('text') or ''}")
    elif args.cmd == "send-bot":
        print(json.dumps(await slim.meetings.send_bot(args.native, url=args.url, platform=args.platform)))
    elif args.cmd == "stop-bot":
        status = await slim.meetings.stop_bot(args.native, platform=args.platform)
        print(f"stop-bot → HTTP {status}")
        if status == 404:
            print(f"stop-bot: this key has no meeting {args.platform}/{args.native} (HTTP 404).", file=sys.stderr)
            return 1
        if not 200 <= status < 300:
            print(f"stop-bot: the stop was refused (HTTP {status}); the bot may still be in the meeting.",
                  file=sys.stderr)
            return 1
    return 0


def main(argv: "list[str] | None" = None) -> None:
    args = parse_args(argv)
    if args.cmd == "login":
        sys.exit(asyncio.run(_login(args)))
    slim = build_slim()
    sys.exit(asyncio.run(_dispatch(args, slim)))
