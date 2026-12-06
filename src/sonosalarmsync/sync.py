"""One sync run: read the calendar, plan, change the Sonos alarms, mark the events."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from . import state
from .config import Config
from .model import AlarmRequest, EventError, is_alarm, parse_event
from .plan import Create, Delete, Forget, Update, Wanted, plan
from .sonos import SonosError

OK, FAILED = "Sonos ✓", "Sonos ✗"


def window(cfg: Config, now: datetime | None = None) -> tuple[datetime, datetime]:
    """[now, now + lookahead) as naive local times."""
    now = now or datetime.now(cfg.tz).replace(tzinfo=None, microsecond=0)
    return now, now + timedelta(hours=cfg.lookahead_hours)


def fetch(cfg: Config, graph, start: datetime, end: datetime) -> list[dict]:
    """The alarm events overlapping [start, end)."""
    events = graph.calendar_view(cfg.calendar, start.replace(tzinfo=cfg.tz), end.replace(tzinfo=cfg.tz),
                                 cfg.time_zone)
    return [e for e in events if is_alarm(e, cfg)]


def _when(r: AlarmRequest) -> str:
    return f"{r.start:%a %d %b %H:%M} {r.label!r} in {r.room}"


def run(cfg: Config, graph, sonos, now: datetime | None = None, dry_run: bool = False,
        out: Callable[[str], None] = print) -> int:
    """Returns the number of errors. Nothing on Sonos changes if the calendar cannot be read."""
    now, end = window(cfg, now)
    events = fetch(cfg, graph, now, end)

    errors: dict[str, str] = {}
    requests: dict[str, AlarmRequest] = {}
    wanted: list[Wanted] = []
    for ev in events:
        try:
            req = parse_event(ev, cfg)
            if req is None:
                continue  # cancelled
            requests[req.event_id] = req
            spec = sonos.resolve(req.room, req.start.time(), req.duration, req.volume,
                                 req.favorite, req.play_mode, req.linked)
        except (EventError, SonosError) as e:
            errors[ev["id"]] = str(e)
            out(f"error: {ev.get('subject')!r}: {e}")
            continue
        wanted.append(Wanted(req.event_id, req.start, spec))

    path = cfg.state_dir / "owned-alarms.json"
    owned = state.load(path)
    live = sonos.load_alarms()
    actions = plan(now, end - now, wanted, owned, live, hold=frozenset(errors))

    for a in actions:
        req = requests.get(a.key)
        what = _when(req) if req else f"event {a.key[-12:]}"
        out(f"{'would ' if dry_run else ''}{type(a).__name__.lower()}: {what}")
        if dry_run:
            continue
        try:
            match a:
                case Create():
                    owned[a.key] = sonos.create(a.spec)
                case Update():
                    sonos.update(a.alarm_id, a.spec)
                case Delete():
                    sonos.delete(a.alarm_id)
                    owned.pop(a.key, None)
                case Forget():
                    owned.pop(a.key, None)
        except Exception as e:  # one bad alarm must not stop the others
            errors[a.key] = f"Sonos refused the change: {e}"
            out(f"error: {what}: {e}")
        state.save(path, owned)  # after each change, so a crash cannot orphan an alarm

    if cfg.mark_events and not dry_run:
        _mark(graph, events, owned, errors, out)
    if not actions and not errors:
        out(f"up to date: {len(owned)} alarm(s) scheduled")
    return len(errors)


def _mark(graph, events: list[dict], owned: dict[str, str], errors: dict[str, str], out) -> None:
    """Tag each alarm event Sonos ✓ / Sonos ✗ so its state shows in Outlook. Occurrences of a
    recurring series are skipped: changing one would turn it into an exception."""
    for ev in events:
        if ev.get("type") == "occurrence":
            continue
        tag = FAILED if ev["id"] in errors else OK if ev["id"] in owned else None
        current = ev.get("categories") or []
        new = [c for c in current if c not in (OK, FAILED)] + ([tag] if tag else [])
        if new != current:
            try:
                graph.set_categories(ev["id"], new)
            except Exception as e:
                out(f"warning: could not mark {ev.get('subject')!r}: {e}")
