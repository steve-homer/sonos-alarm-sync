from datetime import datetime, timedelta

from conftest import event

from sonosalarmsync import cli, sync


class FakeGraph:
    def __init__(self, events):
        self.events = events

    def account(self):
        return "me@example.com"

    def calendar_view(self, calendar, start, end, tz):
        return self.events


def test_show_explains_each_event(cfg, capsys, monkeypatch):
    now = datetime(2026, 12, 6, 12, 0)
    monkeypatch.setattr(cli, "window", lambda c: sync.window(c, now))
    events = [
        event(id="a", start="2026-12-07T06:45:00", end="2026-12-07T07:00:00"),
        event(id="b", start="2026-12-10T07:00:00", end="2026-12-10T07:30:00"),
        event(id="c", subject="Alarm - gym", start="2026-12-07T08:00:00", end="2026-12-07T09:00:00"),
        event(id="d", body="volume: loud"),
    ]
    cli._show(cfg, FakeGraph(events), days=7, everything=True)
    out = capsys.readouterr().out
    assert "Signed in as me@example.com, reading calendar '(default)'" in out
    assert "Mon 07 Dec 06:45-07:00  'Wake up'" in out and "[due now: next sync sets it]" in out
    assert "[alarm set from Wed 09 Dec 08:00]" in out  # 23 h before Thu 07:00
    assert "'Alarm - gym': not an alarm (subject must start 'ALARM:')" in out
    assert "error: volume must be a number" in out
    assert "3 alarm event(s), 4 event(s) in all" in out
