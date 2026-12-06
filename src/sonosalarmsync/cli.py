"""Turn 'ALARM:' events in a Microsoft 365 / Outlook.com calendar into Sonos alarms."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

from . import config, state
from .graph import Graph, GraphError
from .model import EventError, parse_event
from .sonos import Sonos, SonosError
from .sync import fetch, run, window


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="sonos-alarm-sync", description=__doc__)
    ap.add_argument("--config", help="path to config.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login", help="sign in to Microsoft once (device code); the token is cached")
    sub.add_parser("show", help="list the alarm events in the next lookahead_hours (calendar only)")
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
            start, end = window(cfg)
            events = fetch(cfg, graph(), start, end)
            for ev in events:
                try:
                    r = parse_event(ev, cfg)
                    print(f"{ev['subject']!r}: cancelled" if r is None else
                          f"{r.start:%a %d %b %H:%M}-{r.end:%H:%M}  {r.label!r}  room={r.room} "
                          f"volume={r.volume} favorite={r.favorite or '(chime)'} mode={r.play_mode}"
                          f"{' linked' if r.linked else ''}")
                except EventError as e:
                    print(f"{ev['subject']!r}: error: {e}")
            print(f"{len(events)} alarm event(s) between {start:%a %H:%M} and {end:%a %H:%M}", file=sys.stderr)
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


def _log(line: str) -> None:
    """Timestamped, because launchd's log file (unlike journald) adds no times."""
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}", flush=True)


if __name__ == "__main__":
    main()
