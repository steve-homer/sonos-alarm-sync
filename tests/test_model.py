from datetime import datetime, time

import pytest
from conftest import event

from sonosalarmsync.model import EventError, parse_event, parse_options


def test_basic_event(cfg):
    r = parse_event(event(), cfg)
    assert r.label == "Wake up"
    assert r.start == datetime(2026, 12, 7, 6, 45)
    assert r.duration == time(0, 30)
    assert (r.room, r.volume, r.favorite, r.linked, r.play_mode) == ("Bedroom", 20, None, False, "NORMAL")


def test_not_an_alarm_or_cancelled(cfg):
    assert parse_event(event(subject="Dentist"), cfg) is None
    assert parse_event(event(isCancelled=True), cfg) is None


def test_prefix_is_case_insensitive(cfg):
    assert parse_event(event(subject="alarm:  School run"), cfg).label == "School run"


def test_options_from_body_and_location(cfg):
    body = "Wake up gently\r\n\r\nvolume: 12\r\nFavourite = BBC Radio 4\r\nlinked: yes\r\nmode: shuffle\r\n"
    r = parse_event(event(body=body, location="Kitchen"), cfg)
    assert (r.room, r.volume, r.favorite, r.linked, r.play_mode) == ("Kitchen", 12, "BBC Radio 4", True,
                                                                    "SHUFFLE_NOREPEAT")


def test_room_line_beats_location(cfg):
    assert parse_event(event(body="room: Office", location="Kitchen"), cfg).room == "Office"


def test_unknown_keys_ignored():
    assert parse_options("Note: bring towel\nvolume: 5\nvolume: 9") == {"volume": "5"}


def test_zero_length_event_gets_default_duration(cfg):
    r = parse_event(event(end="2026-12-07T06:45:00.0000000"), cfg)
    assert r.duration == time(0, 30)


def test_utc_times_are_converted(cfg):
    # 06:45 UTC on 7 Jul is 07:45 BST
    r = parse_event(event(start="2026-07-07T06:45:00", end="2026-07-07T07:00:00", tz="UTC"), cfg)
    assert r.start == datetime(2026, 7, 7, 7, 45)


@pytest.mark.parametrize("ev, msg", [
    (event(isAllDay=True), "all-day"),
    (event(body="volume: loud"), "number"),
    (event(body="volume: 101"), "0..100"),
    (event(body="mode: disco"), "mode"),
    (event(tz="Pacific Standard Time"), "time zone"),
])
def test_bad_events(cfg, ev, msg):
    with pytest.raises(EventError, match=msg):
        parse_event(ev, cfg)


def test_no_room(cfg):
    from dataclasses import replace
    with pytest.raises(EventError, match="no room"):
        parse_event(event(), replace(cfg, default_room=""))
