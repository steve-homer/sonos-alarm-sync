"""Which Sonos alarms this service created: event id -> Sonos alarm id."""

from __future__ import annotations

import json
from pathlib import Path


def load(path: Path) -> dict[str, str]:
    return json.loads(path.read_text()) if path.exists() else {}


def save(path: Path, owned: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(sorted(owned.items())), indent=2) + "\n")
    tmp.replace(path)
