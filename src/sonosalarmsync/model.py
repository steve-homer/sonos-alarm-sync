"""Read an alarm request out of a Microsoft Graph calendar event.

The subject must start with the prefix ("ALARM: Wake up"). The start time is
when the alarm sounds, and the event's length is how long it plays. The room is
the event's location, or the configured default. Optional settings go in the
body as "key: value" or "key = value" lines; other lines are ignored:

    room: Kitchen          (overrides the location)
    volume: 15             (0..100)
    favorite: BBC Radio 4  (a Sonos favourite by name; default is the chime)
    linked: yes            (also play on speakers grouped with the room)
    mode: shuffle          (normal, shuffle, repeat_all, ...)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone

from .config import Config

PLAY_MODES = {"NORMAL", "SHUFFLE_NOREPEAT", "SHUFFLE", "REPEAT_ALL", "REPEAT_ONE", "SHUFFLE_REPEAT_ONE"}
_MODE_ALIASES = {"SHUFFLE": "SHUFFLE_NOREPEAT", "REPEAT": "REPEAT_ALL"}  # Sonos's SHUFFLE also repeats
_KEYS = {
    "room": "room", "speaker": "room",
    "volume": "volume", "vol": "volume",
    "favorite": "favorite", "favourite": "favorite", "play": "favorite", "source": "favorite",
    "linked": "linked", "group": "linked",
    "mode": "mode",
}
_LINE = re.compile(r"^\s*([A-Za-z]+)\s*[:=]\s*(.+?)\s*$")
_MAX_DURATION = timedelta(hours=23, minutes=59)


class EventError(ValueError):
    """The event is an alarm request but cannot be turned into an alarm."""


@dataclass(frozen=True)
class AlarmRequest:
    event_id: str
    label: str
    start: datetime  # naive, in the configured time zone
    end: datetime
    room: str
    volume: int
    favorite: str | None
    linked: bool
    play_mode: str

    @property
    def duration(self) -> time:
        d = min(self.end - self.start, _MAX_DURATION)
        return (datetime.min + d).time()


def is_alarm(event: dict, cfg: Config) -> bool:
    subject = event.get("subject") or ""
    return subject.casefold().startswith(cfg.subject_prefix.casefold())


def graph_time(value: dict, cfg: Config) -> datetime:
    """A Graph dateTimeTimeZone, as a naive local time in the configured zone."""
    text = value["dateTime"].split(".")[0]  # Graph gives 7 fractional digits
    dt = datetime.fromisoformat(text)
    zone = value.get("timeZone", "")
    if zone == cfg.time_zone:
        return dt
    if zone in ("UTC", "Etc/UTC", "tzone://Microsoft/Utc"):
        return dt.replace(tzinfo=timezone.utc).astimezone(cfg.tz).replace(tzinfo=None)
    raise EventError(f"unexpected time zone {zone!r} from Graph")


def parse_options(body: str) -> dict[str, str]:
    opts: dict[str, str] = {}
    for line in body.splitlines():
        m = _LINE.match(line)
        if m and m.group(1).casefold() in _KEYS:
            opts.setdefault(_KEYS[m.group(1).casefold()], m.group(2))
    return opts


def parse_event(event: dict, cfg: Config) -> AlarmRequest | None:
    """The alarm an event asks for; None if it is not an alarm event or is cancelled."""
    if not is_alarm(event, cfg) or event.get("isCancelled"):
        return None
    label = event["subject"][len(cfg.subject_prefix):].strip() or "Alarm"
    if event.get("isAllDay"):
        raise EventError("all-day event: give it a start time")

    start = graph_time(event["start"], cfg)
    end = graph_time(event["end"], cfg)
    if end <= start:
        end = start + timedelta(minutes=cfg.default_duration_minutes)

    opts = parse_options((event.get("body") or {}).get("content") or "")
    location = ((event.get("location") or {}).get("displayName") or "").strip()
    room = opts.get("room") or location or cfg.default_room
    if not room:
        raise EventError("no room: set the event's location, a 'room:' line, or default_room")

    try:
        volume = int(opts.get("volume", cfg.default_volume))
    except ValueError:
        raise EventError(f"volume must be a number, not {opts['volume']!r}") from None
    if not 0 <= volume <= 100:
        raise EventError(f"volume must be 0..100, not {volume}")

    mode = opts.get("mode", "NORMAL").upper().replace(" ", "_")
    mode = _MODE_ALIASES.get(mode, mode)
    if mode not in PLAY_MODES:
        raise EventError(f"unknown mode {opts['mode']!r}")

    linked = opts.get("linked", "no").casefold() in ("yes", "y", "true", "1", "on")
    return AlarmRequest(event["id"], label, start, end, room, volume, opts.get("favorite"), linked, mode)
