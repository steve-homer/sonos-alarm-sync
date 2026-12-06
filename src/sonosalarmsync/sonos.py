"""The Sonos household on the local network, through SoCo (the speakers' UPnP API).

Sonos's cloud Control API has no alarm endpoints, so this must run on the same
network as the speakers.
"""

from __future__ import annotations

import soco
from soco.alarms import Alarm, Alarms

from .plan import AlarmSpec

CHIME = "x-rincon-buzzer:0"


class SonosError(RuntimeError):
    pass


class Sonos:
    def __init__(self, host: str = ""):
        zones = soco.SoCo(host).all_zones if host else soco.discover(timeout=5)
        if not zones:
            raise SonosError("No Sonos speakers found on the network (set sonos_host if discovery fails)")
        self.by_name = {z.player_name.casefold(): z for z in zones if z.is_visible}
        self.by_uid = {z.uid: z for z in zones}
        self.any = next(iter(self.by_name.values()))
        self._favorites: dict[str, tuple[str, str]] | None = None
        self.alarms: dict[str, Alarm] = {}

    def rooms(self) -> list[str]:
        return sorted(z.player_name for z in self.by_name.values())

    def favorites(self) -> dict[str, tuple[str, str]]:
        """Favourite title (casefolded) -> (uri, metadata)."""
        if self._favorites is None:
            self._favorites = {}
            for fav in self.any.music_library.get_sonos_favorites(complete_result=True):
                if fav.resources:
                    self._favorites[fav.title.casefold()] = (fav.resources[0].uri, fav.resource_meta_data)
        return self._favorites

    def resolve(self, room: str, start_time, duration, volume: int, favorite: str | None,
                play_mode: str, linked: bool) -> AlarmSpec:
        zone = self.by_name.get(room.casefold())
        if zone is None:
            raise SonosError(f"no Sonos room {room!r} (have: {', '.join(self.rooms())})")
        uri, meta = None, ""
        if favorite:
            found = self.favorites().get(favorite.casefold())
            if found is None:
                raise SonosError(f"no Sonos favourite {favorite!r}")
            uri, meta = found
        return AlarmSpec(zone.uid, start_time, duration, volume, uri, play_mode, linked, program_metadata=meta)

    def load_alarms(self) -> dict[str, AlarmSpec]:
        """Every alarm in the household, by id."""
        store = Alarms()
        store.update(self.any)
        self.alarms = dict(store.alarms)
        return {aid: _spec(a) for aid, a in self.alarms.items()}

    def _apply(self, alarm: Alarm, spec: AlarmSpec) -> None:
        alarm.zone = self.by_uid[spec.room_uid]
        alarm.start_time, alarm.duration = spec.start_time, spec.duration
        alarm.recurrence, alarm.enabled = spec.recurrence, spec.enabled
        alarm.program_uri, alarm.program_metadata = spec.program_uri, spec.program_metadata
        alarm.play_mode, alarm.volume = spec.play_mode, spec.volume
        alarm.include_linked_zones = spec.linked
        alarm.save()

    def create(self, spec: AlarmSpec) -> str:
        alarm = Alarm(self.by_uid[spec.room_uid])
        self._apply(alarm, spec)
        return alarm.alarm_id

    def update(self, alarm_id: str, spec: AlarmSpec) -> None:
        self._apply(self.alarms[alarm_id], spec)

    def delete(self, alarm_id: str) -> None:
        alarm = self.alarms[alarm_id]
        if alarm.zone is None:  # its speaker was not found; any speaker can delete it
            alarm.zone = self.any
        alarm.remove()


def _spec(a: Alarm) -> AlarmSpec:
    uri = None if a.program_uri in (None, CHIME) else a.program_uri
    room = a.zone.uid if a.zone is not None else (a.room_uuid or "")
    return AlarmSpec(room, a.start_time, a.duration, int(a.volume), uri, a.play_mode,
                     bool(a.include_linked_zones), a.recurrence, bool(a.enabled), a.program_metadata or "")
