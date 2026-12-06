"""run() end to end, with fake Graph and Sonos."""

from datetime import datetime

from conftest import event

from sonosalarmsync import state
from sonosalarmsync.plan import AlarmSpec
from sonosalarmsync.sonos import SonosError
from sonosalarmsync.sync import FAILED, OK, run

NOW = datetime(2026, 12, 6, 22, 0)


class FakeGraph:
    def __init__(self, events):
        self.events, self.patched = events, {}

    def calendar_view(self, calendar, start, end, tz):
        assert start.tzinfo and end.tzinfo
        return self.events

    def set_categories(self, event_id, categories):
        self.patched[event_id] = categories


class FakeSonos:
    rooms = {"bedroom": "RINCON_B", "kitchen": "RINCON_K"}

    def __init__(self):
        self.live: dict[str, AlarmSpec] = {}
        self.next_id = 10

    def resolve(self, room, start_time, duration, volume, favorite, play_mode, linked):
        if room.casefold() not in self.rooms:
            raise SonosError(f"no Sonos room {room!r}")
        return AlarmSpec(self.rooms[room.casefold()], start_time, duration, volume, None, play_mode, linked)

    def load_alarms(self):
        return dict(self.live)

    def create(self, spec):
        self.next_id += 1
        self.live[str(self.next_id)] = spec
        return str(self.next_id)

    def update(self, alarm_id, spec):
        self.live[alarm_id] = spec

    def delete(self, alarm_id):
        del self.live[alarm_id]


def test_create_then_idempotent_then_delete(cfg):
    graph, sonos, lines = FakeGraph([event(), event(id="x", subject="Dentist")]), FakeSonos(), []
    assert run(cfg, graph, sonos, now=NOW, out=lines.append) == 0
    assert list(sonos.live.values())[0].start_time.isoformat() == "06:45:00"
    assert state.load(cfg.state_dir / "owned-alarms.json") == {"e1": "11"}
    assert graph.patched == {"e1": [OK]}

    graph.events[0]["categories"] = [OK]
    lines.clear()
    assert run(cfg, graph, sonos, now=NOW, out=lines.append) == 0
    assert lines == ["up to date: 1 alarm(s) scheduled"]

    graph.events = []  # event deleted in Outlook
    run(cfg, graph, sonos, now=NOW, out=lines.append)
    assert sonos.live == {} and state.load(cfg.state_dir / "owned-alarms.json") == {}


def test_bad_room_is_reported_and_marked(cfg):
    graph, sonos = FakeGraph([event(location="Attic")]), FakeSonos()
    assert run(cfg, graph, sonos, now=NOW, out=lambda s: None) == 1
    assert sonos.live == {} and graph.patched == {"e1": [FAILED]}


def test_typo_does_not_delete_existing_alarm(cfg):
    graph, sonos = FakeGraph([event()]), FakeSonos()
    run(cfg, graph, sonos, now=NOW, out=lambda s: None)
    graph.events[0]["location"] = {"displayName": "Attic"}
    run(cfg, graph, sonos, now=NOW, out=lambda s: None)
    assert len(sonos.live) == 1


def test_dry_run_changes_nothing(cfg):
    graph, sonos, lines = FakeGraph([event()]), FakeSonos(), []
    run(cfg, graph, sonos, now=NOW, dry_run=True, out=lines.append)
    assert sonos.live == {} and graph.patched == {} and lines[0].startswith("would create")


def test_recurring_occurrences_are_not_marked(cfg):
    graph = FakeGraph([event(type="occurrence")])
    run(cfg, graph, FakeSonos(), now=NOW, out=lambda s: None)
    assert graph.patched == {}
