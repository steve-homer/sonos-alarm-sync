from pathlib import Path

import pytest

from sonosalarmsync.config import Config


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return Config(client_id="test", default_room="Bedroom", state_dir=tmp_path)


def event(id="e1", subject="ALARM: Wake up", start="2026-12-07T06:45:00.0000000",
          end="2026-12-07T07:15:00.0000000", body="", location="", tz="Europe/London", **kw) -> dict:
    return {
        "id": id, "subject": subject, "type": kw.pop("type", "singleInstance"),
        "start": {"dateTime": start, "timeZone": tz}, "end": {"dateTime": end, "timeZone": tz},
        "isAllDay": False, "isCancelled": False, "categories": [],
        "location": {"displayName": location}, "body": {"contentType": "text", "content": body}, **kw,
    }
