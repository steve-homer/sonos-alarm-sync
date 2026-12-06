"""Turn 'ALARM:' events in a Microsoft 365 / Outlook.com calendar into Sonos alarms."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta

from . import config, state
from .graph import Graph, GraphError
from .model import EventError, graph_time, is_alarm, parse_event
from .sonos import Sonos, SonosError
from .sync import run, window


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="sonos-alarm-sync", description=__doc__)
    ap.add_argument("--config", help="path to config.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login", help="sign in to Microsoft once (device code); the token is cached")
    p = sub.add_parser("show", help="list the calendar's alarm events and how they are read (calendar only)")
    p.add_argument("--days", type=float, default=7, help="how far ahead to look (default 7)")
    p.add_argument("--all", action="store_true", help="also list events that are not alarms")
    sub.add_parser("rooms", help="list Sonos rooms, favourites and alarms")
    p = sub.add_parser("sync", help="create, update and delete Sonos alarms to match the calendar")
    p.add_argument("--dry-run", action="store_true", help="print the changes without making them")
    args = ap.parse_args(argv)

    cfg = config.load(args.config)

    def graph() -> Graph:
        return Graph(cfg.client_id, cfg.tenant, cfg.scopes, cfg.state_dir / "token-cache.json")

    try:
        if args.cmd == "login":
            print(f"Signed in as {graph().login()}")
        elif args.cmd == "show":
            _show(cfg, graph(), args.days, args.all)
        elif args.cmd == "rooms":
            sonos = Sonos(cfg.sonos_host)
            print("Rooms:", ", ".join(sonos.rooms()))
            print("Favourites:", ", ".join(sorted(f.title for f in
                  sonos.any.music_library.get_sonos_favorites(complete_result=True))) or "(none)")
            owned = set(state.load(cfg.state_dir / "owned-alarms.json").values())
            names = {uid: z.player_name for uid, z in sonos.by_uid.items()}
            for aid, s in sorted(sonos.load_alarms().items(), key=lambda kv: kv[1].start_time):
                print(f"  alarm {aid}: {s.start_time:%H:%M} {s.recurrence:<9} {names.get(s.room_uid, '?'):<14}"
                      f" vol {s.volume:<3} {'on ' if s.enabled else 'off'}{'  (managed)' if aid in owned else ''}")
        elif args.cmd == "sync":
            sys.exit(1 if run(cfg, graph(), Sonos(cfg.sonos_host), dry_run=args.dry_run, out=_log) else 0)
    except (GraphError, SonosError) as e:
        if args.cmd == "sync":
            _log(f"error: {e}")
            sys.exit(1)
        sys.exit(str(e))


def _show(cfg, graph: Graph, days: float, everything: bool) -> None:
    print(f"Signed in as {graph.account()}, reading calendar {cfg.calendar or '(default)'!r}")
    now, alarm_from = window(cfg)
    end = now + timedelta(days=days)
    events = graph.calendar_view(cfg.calendar, now.replace(tzinfo=cfg.tz), end.replace(tzinfo=cfg.tz),
                                 cfg.time_zone)
    alarms = 0
    for ev in events:
        subject = ev.get("subject") or ""
        if not is_alarm(ev, cfg):
            if everything:
                print(f"  {_start(ev, cfg)}  {subject!r}: not an alarm (subject must start {cfg.subject_prefix!r})")
            continue
        alarms += 1
        try:
            r = parse_event(ev, cfg)
        except EventError as e:
            print(f"  {_start(ev, cfg)}  {subject!r}: error: {e}")
            continue
        if r is None:
            print(f"  {_start(ev, cfg)}  {subject!r}: cancelled")
            continue
        when = ("started: left as is" if r.start <= now else
                "due now: next sync sets it" if r.start < alarm_from else
                f"alarm set from {r.start - (alarm_from - now):%a %d %b %H:%M}")
        print(f"  {r.start:%a %d %b %H:%M}-{r.end:%H:%M}  {r.label!r}  room={r.room} volume={r.volume} "
              f"favorite={r.favorite or '(chime)'} mode={r.play_mode}{' linked' if r.linked else ''}  [{when}]")
    print(f"{alarms} alarm event(s), {len(events)} event(s) in all, {now:%a %d %b %H:%M} to {end:%a %d %b %H:%M}")


def _start(ev: dict, cfg) -> str:
    try:
        return f"{graph_time(ev['start'], cfg):%a %d %b %H:%M}"
    except (EventError, KeyError, ValueError):
        return "?"


def _log(line: str) -> None:
    """Timestamped, because launchd's log file (unlike journald) adds no times."""
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}", flush=True)


if __name__ == "__main__":
    main()
