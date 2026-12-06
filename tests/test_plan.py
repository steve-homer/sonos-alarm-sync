from datetime import datetime, time, timedelta

from sonosalarmsync.plan import AlarmSpec, Create, Delete, Forget, Update, Wanted, plan

NOW = datetime(2026, 12, 6, 22, 0)
DAY = timedelta(hours=23)


def spec(hour=6, minute=45, volume=20, **kw) -> AlarmSpec:
    return AlarmSpec("RINCON_1", time(hour, minute), time(0, 30), volume, **kw)


def want(key="e1", start=datetime(2026, 12, 7, 6, 45), s=None) -> Wanted:
    return Wanted(key, start, s or spec())


def test_new_event_creates():
    assert plan(NOW, DAY, [want()], {}, {}) == [Create("e1", spec())]


def test_matching_alarm_is_left_alone():
    assert plan(NOW, DAY, [want()], {"e1": "7"}, {"7": spec()}) == []


def test_metadata_differences_are_ignored():
    live = {"7": spec(program_metadata="<rewritten by Sonos/>")}
    assert plan(NOW, DAY, [want()], {"e1": "7"}, live) == []


def test_edited_event_updates():
    assert plan(NOW, DAY, [want(s=spec(volume=10))], {"e1": "7"}, {"7": spec()}) == [Update("e1", "7", spec(volume=10))]


def test_alarm_deleted_on_sonos_is_recreated():
    assert plan(NOW, DAY, [want()], {"e1": "7"}, {}) == [Create("e1", spec())]


def test_event_removed_from_calendar_deletes():
    assert plan(NOW, DAY, [], {"e1": "7"}, {"7": spec()}) == [Delete("e1", "7")]


def test_owned_alarm_gone_from_both_is_forgotten():
    assert plan(NOW, DAY, [], {"e1": "7"}, {}) == [Forget("e1")]


def test_started_event_is_not_created_or_changed():
    started = want(start=NOW - timedelta(minutes=5), s=spec(volume=99))
    assert plan(NOW, DAY, [started], {}, {}) == []
    assert plan(NOW, DAY, [started], {"e1": "7"}, {"7": spec()}) == []


def test_event_beyond_lookahead_is_not_created_and_its_alarm_removed():
    far = want(start=NOW + DAY + timedelta(minutes=1))
    assert plan(NOW, DAY, [far], {}, {}) == []
    assert plan(NOW, DAY, [far], {"e1": "7"}, {"7": spec()}) == [Delete("e1", "7")]


def test_held_events_keep_their_alarm():
    assert plan(NOW, DAY, [], {"e1": "7"}, {"7": spec()}, hold=frozenset({"e1"})) == []


def test_other_alarms_are_never_touched():
    assert plan(NOW, DAY, [], {}, {"3": spec(hour=7)}) == []
