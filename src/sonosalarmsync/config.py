"""Settings from config.toml, with defaults and checks."""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CONFIG_PATHS = [Path("config.toml"), Path.home() / ".config" / "sonos-alarm-sync" / "config.toml"]


@dataclass(frozen=True)
class Config:
    client_id: str
    tenant: str = "consumers"
    calendar: str = ""  # "" = the default calendar
    subject_prefix: str = "ALARM:"
    time_zone: str = "Europe/London"
    lookahead_hours: float = 23
    default_room: str = ""
    default_volume: int = 20
    default_duration_minutes: int = 30
    mark_events: bool = True
    sonos_host: str = ""  # any one speaker's IP, if multicast discovery does not work
    state_dir: Path = Path.home() / ".local" / "state" / "sonos-alarm-sync"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.time_zone)

    @property
    def scopes(self) -> list[str]:
        return ["Calendars.ReadWrite" if self.mark_events else "Calendars.Read"]


def load(path: str | None) -> Config:
    candidates = [Path(path)] if path else CONFIG_PATHS
    raw: dict | None = None
    for p in candidates:
        if p.exists():
            raw = tomllib.loads(p.read_text())
            break
    if raw is None:
        sys.exit(f"Config file not found: {path or ' or '.join(map(str, CONFIG_PATHS))}")

    known = set(Config.__dataclass_fields__)
    unknown = set(raw) - known
    if unknown:
        sys.exit(f"Unknown setting(s) in config: {', '.join(sorted(unknown))}")
    if not raw.get("client_id"):
        sys.exit("config needs client_id (the Entra app's Application (client) ID); see README")

    state = os.environ.get("STATE_DIRECTORY") or raw.pop("state_dir", None)
    if state:
        raw["state_dir"] = Path(state).expanduser()
    cfg = Config(**raw)

    try:
        cfg.tz
    except ZoneInfoNotFoundError:
        sys.exit(f"Unknown time_zone {cfg.time_zone!r}")
    # A Sonos alarm has a time of day but no date. A ONCE alarm fires at the next
    # occurrence of that time, so it is only right for an event less than a day away.
    if not 0 < cfg.lookahead_hours <= 24:
        sys.exit("lookahead_hours must be more than 0 and at most 24")
    if not 0 <= cfg.default_volume <= 100:
        sys.exit("default_volume must be 0..100")
    return cfg
