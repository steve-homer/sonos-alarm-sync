"""Work out which Sonos alarm changes make the alarms match the calendar.

Pure: no network. The service owns only the alarms it created (recorded in its
state file by event id), and never touches any other alarm.

Sonos alarms have a time of day but no date, so each event gets a ONCE alarm
only once it is less than `lookahead` away, when the next occurrence of that
time is the event itself. Once an event has started its alarm is left alone,
and it is removed when the event ends or leaves the calendar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta


@dataclass(frozen=True)
class AlarmSpec:
    """The settings of one Sonos alarm. Equal specs mean nothing to change."""
    room_uid: str
    start_time: time
    duration: time
    volume: int
    program_uri: str | None = None  # None: the Sonos chime
    play_mode: str = "NORMAL"
    linked: bool = False
    recurrence: str = "ONCE"
    enabled: bool = True
    program_metadata: str = field(default="", compare=False)  # Sonos may rewrite it


@dataclass(frozen=True)
class Wanted:
    """An alarm event from the calendar, keyed by its event id."""
    key: str
    start: datetime
    spec: AlarmSpec


@dataclass(frozen=True)
class Create:
    key: str
    spec: AlarmSpec


@dataclass(frozen=True)
class Update:
    key: str
    alarm_id: str
    spec: AlarmSpec


@dataclass(frozen=True)
class Delete:
    key: str
    alarm_id: str


@dataclass(frozen=True)
class Forget:
    """An owned alarm that no longer exists on Sonos (deleted in the app, or fired and cleared)."""
    key: str


Action = Create | Update | Delete | Forget


def plan(
    now: datetime,
    lookahead: timedelta,
    wanted: list[Wanted],
    owned: dict[str, str],
    live: dict[str, AlarmSpec],
    hold: frozenset[str] = frozenset(),
) -> list[Action]:
    """`hold`: keys of alarm events that could not be read or resolved (a typo in the
    room, say). Their existing alarms are left as they are rather than deleted."""
    actions: list[Action] = []
    keys = set()
    for w in wanted:
        keys.add(w.key)
        alarm_id = owned.get(w.key)
        exists = alarm_id is not None and alarm_id in live
        if w.start <= now:
            continue  # already started (or ringing): leave as is
        if w.start >= now + lookahead:
            if exists:
                actions.append(Delete(w.key, alarm_id))  # event moved out of range
            elif alarm_id is not None:
                actions.append(Forget(w.key))
        elif exists:
            if live[alarm_id] != w.spec:
                actions.append(Update(w.key, alarm_id, w.spec))
        else:
            actions.append(Create(w.key, w.spec))  # new, or deleted on Sonos: the calendar wins

    for key, alarm_id in owned.items():
        if key not in keys and key not in hold:
            actions.append(Delete(key, alarm_id) if alarm_id in live else Forget(key))
    return actions
