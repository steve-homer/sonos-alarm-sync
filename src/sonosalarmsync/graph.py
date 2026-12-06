"""Microsoft Graph: sign-in (device code, cached refresh token) and calendar reads."""

from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path

import httpx
import msal

GRAPH = "https://graph.microsoft.com/v1.0"
_SELECT = "id,subject,start,end,isAllDay,isCancelled,location,body,categories,type"


class GraphError(RuntimeError):
    pass


class NotSignedIn(GraphError):
    pass


class Graph:
    def __init__(self, client_id: str, tenant: str, scopes: list[str], cache_path: Path):
        self.scopes = scopes
        self.cache_path = cache_path
        self.cache = msal.SerializableTokenCache()
        if cache_path.exists():
            self.cache.deserialize(cache_path.read_text())
        self.app = msal.PublicClientApplication(
            client_id, authority=f"https://login.microsoftonline.com/{tenant}", token_cache=self.cache
        )
        self.http = httpx.Client(base_url=GRAPH, timeout=30)

    # --- sign-in ---

    def _save_cache(self) -> None:
        if self.cache.has_state_changed:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(".tmp")
            tmp.write_text(self.cache.serialize())
            os.chmod(tmp, 0o600)
            tmp.replace(self.cache_path)

    def login(self) -> str:
        """Interactive device-code sign-in. Returns the signed-in account's username."""
        flow = self.app.initiate_device_flow(scopes=self.scopes)
        if "user_code" not in flow:
            raise GraphError(f"Could not start sign-in: {flow.get('error_description', flow)}")
        print(flow["message"], flush=True)
        result = self.app.acquire_token_by_device_flow(flow)
        if "access_token" not in result:
            raise GraphError(f"Sign-in failed: {result.get('error_description', result)}")
        self._save_cache()
        return result.get("id_token_claims", {}).get("preferred_username", "?")

    def account(self) -> str:
        accounts = self.app.get_accounts()
        return accounts[0].get("username", "?") if accounts else "(nobody: run login)"

    def _token(self) -> str:
        accounts = self.app.get_accounts()
        result = self.app.acquire_token_silent(self.scopes, account=accounts[0]) if accounts else None
        self._save_cache()
        if not result or "access_token" not in result:
            raise NotSignedIn("Not signed in to Microsoft (or the sign-in expired): run `sonos-alarm-sync login`")
        return result["access_token"]

    # --- requests ---

    def _request(self, method: str, url: str, prefer: list[str] | None = None, **kw) -> dict:
        headers = {"Authorization": f"Bearer {self._token()}"}
        if prefer:
            headers["Prefer"] = ", ".join(prefer)
        for attempt in range(3):
            r = self.http.request(method, url, headers=headers, **kw)
            if r.status_code in (429, 503, 504) and attempt < 2:
                time.sleep(min(int(r.headers.get("Retry-After", "5")), 30))
                continue
            if r.is_error:
                raise GraphError(f"Graph {method} {url.split('?')[0]}: {r.status_code} {r.text[:300]}")
            return r.json() if r.content else {}
        raise AssertionError("unreachable")

    def calendar_path(self, name: str) -> str:
        """/me or /me/calendars/{id} for a calendar picked by name ("" = the default calendar)."""
        if not name:
            return "/me"
        data = self._request("GET", "/me/calendars", params={"$select": "id,name", "$top": "200"})
        for cal in data.get("value", []):
            if cal["name"].casefold() == name.casefold():
                return f"/me/calendars/{cal['id']}"
        names = ", ".join(c["name"] for c in data.get("value", []))
        raise GraphError(f"No calendar named {name!r} (have: {names})")

    def calendar_view(self, calendar: str, start: datetime, end: datetime, time_zone: str) -> list[dict]:
        """Every event overlapping [start, end), recurring series expanded into occurrences.
        `start` and `end` must be timezone-aware. Times come back in `time_zone`, bodies as text."""
        url: str | None = f"{self.calendar_path(calendar)}/calendarView"
        params: dict | None = {
            "startDateTime": start.isoformat(), "endDateTime": end.isoformat(),
            "$select": _SELECT, "$top": "100", "$orderby": "start/dateTime",
        }
        prefer = [f'outlook.timezone="{time_zone}"', 'outlook.body-content-type="text"']
        events: list[dict] = []
        while url:
            data = self._request("GET", url, prefer=prefer, params=params)
            events += data.get("value", [])
            url, params = data.get("@odata.nextLink"), None  # nextLink carries the query
        return events

    def set_categories(self, event_id: str, categories: list[str]) -> None:
        self._request("PATCH", f"/me/events/{event_id}", json={"categories": categories})
