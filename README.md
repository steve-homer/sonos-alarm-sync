# sonos-alarm-sync

Turns events in a Microsoft 365 / Outlook.com calendar whose subject starts
with `ALARM:` into real Sonos alarms. They show in the Sonos app, can be
snoozed, and ring even if this service is down at the time.

A computer on the same network as the speakers runs it every few minutes: a
Mac with a LaunchAgent ([Running on a Mac](#running-on-a-mac)) or a Linux
server with a systemd timer ([Linux server setup](#linux-server-setup)).
Each run:

1. reads the calendar through Microsoft Graph, for the next `lookahead_hours`;
2. turns each `ALARM:` event into the alarm it asks for;
3. compares that with the Sonos alarms it created earlier (listed in its state
   directory) and creates, updates or deletes alarms to match;
4. tags each alarm event `Sonos ✓` or `Sonos ✗` in Outlook.

The calendar is the source of truth. Alarms the service did not create are
never touched. An alarm it created and you delete in the Sonos app comes back
on the next run, so to cancel one, delete or edit the event.

## Writing an alarm event

| Event field | Alarm setting |
|---|---|
| Subject `ALARM: Wake up` | marks it as an alarm (the rest is a label) |
| Start time | when the alarm sounds |
| Length | how long it plays (zero length: `default_duration_minutes`) |
| Location | the Sonos room (otherwise `default_room`) |
| Body lines | the options below; any other text is ignored |

```
volume: 15              0..100 (default_volume)
favorite: BBC Radio 4   a Sonos favourite by name; without it, the Sonos chime
room: Kitchen           overrides the location
linked: yes             also play on speakers grouped with the room
mode: shuffle           normal, shuffle, repeat_all, repeat_one, ...
```

Recurring events work: each occurrence gets its own alarm. All-day events
can't be alarms. An event that can't be set (an unknown room or favourite, a
bad volume) is tagged `Sonos ✗`, the reason is in the log, and any alarm it
already had is left in place. Occurrences of a recurring series are not tagged,
because changing one occurrence would detach it from the series.

### Why alarms only appear a day ahead

A Sonos alarm has a time of day and a repeat rule but no date. A `ONCE` alarm
fires at the next occurrence of its time, so next Tuesday's 07:00 alarm, set
today, would ring tomorrow. The service therefore creates each alarm only when
its event is less than `lookahead_hours` (at most 24) away, and removes it once
the event has ended.

Sonos alarms use the speakers' clock. Set `time_zone` to the time zone the
Sonos app has for your system.

Sonos's cloud Control API has no alarm endpoints, so this uses the speakers'
local UPnP API (through [SoCo](https://github.com/SoCo/SoCo)) and must run on
the same network as them.

## Microsoft sign-in (once)

1. <https://entra.microsoft.com> → App registrations → New registration.
   Name it `sonos-alarm-sync`. For an Outlook.com or Microsoft 365
   Personal/Family account, choose *Personal Microsoft accounts only*
   (and keep `tenant = "consumers"`). For a work account, choose *this
   organizational directory only* and set `tenant` to the tenant ID.
2. Authentication → Advanced settings → *Allow public client flows*: **Yes**
   (this enables device-code sign-in; no client secret is needed).
3. API permissions → Add → Microsoft Graph → Delegated → `Calendars.ReadWrite`
   (`Calendars.Read` is enough with `mark_events = false`).
4. Put the *Application (client) ID* in `config.toml` as `client_id`.
5. On the machine that runs it, as the user it runs as:
   `uv run sonos-alarm-sync login`, then open the link it prints and enter the code.

The refresh token is cached in `$STATE_DIRECTORY/token-cache.json` (mode 600)
and renewed on every run. If a run reports that the sign-in expired (for
example after a password change, or ~90 days without a run), run `login` again.

## Running on a Mac

```sh
brew install uv
git clone https://github.com/steve-homer/sonos-alarm-sync.git && cd sonos-alarm-sync
uv sync
uv run sonos-alarm-sync login
uv run sonos-alarm-sync rooms            # allow "find devices on your local network" if asked
uv run sonos-alarm-sync sync --dry-run
deploy/install-macos                     # run every 5 minutes from now on
tail -f ~/Library/Logs/sonos-alarm-sync.log
```

`deploy/install-macos` writes `~/Library/LaunchAgents/local.sonos-alarm-sync.plist`
and loads it; `deploy/install-macos --uninstall` removes it. Run the installer
again after moving the checkout. It runs the checkout as it is: update it with
`git pull` (the Linux `run` script pulls by itself).

Things to know on a Mac:

- **It only runs while you are logged in and the Mac is awake.** An alarm that
  is already on Sonos rings whether the Mac is on or not; what a sleeping Mac
  misses is creating, changing or removing alarms. An event made the night
  before is picked up as long as the Mac runs a sync before it sleeps or after
  it wakes, before the alarm time. To keep it awake: System Settings → Energy
  (or Battery → Options) → *Prevent automatic sleeping when the display is off*.
- **Local Network permission.** macOS asks before a program can reach devices on
  your network. If the log says *No Sonos speakers found* (or connections to the
  speakers time out) while `rooms` works in Terminal, look in System Settings →
  Privacy & Security → Local Network and turn on the entry for `uv` or `python`.
  Setting `sonos_host` to a speaker's IP avoids multicast discovery but still
  needs this permission.
- The sign-in is cached in `~/.local/state/sonos-alarm-sync/`, the same folder
  `login` uses in Terminal, so signing in once covers both.

## Linux server setup

The server follows the `/srv/jobs` convention, as getPoolCal does: an
unprivileged `jobs` user, uv and user-level systemd units. It needs to reach
the speakers by multicast; if discovery fails, set `sonos_host` to one speaker's
IP address.

```sh
# on the server, as jobs:
/srv/jobs/new-job sonos-alarm-sync https://github.com/steve-homer/sonos-alarm-sync.git "*:0/5"
cd /srv/jobs/sonos-alarm-sync
STATE_DIRECTORY=~/.local/state/sonos-alarm-sync uv run sonos-alarm-sync login
systemctl --user start job@sonos-alarm-sync && journalctl --user -u job@sonos-alarm-sync -e
```

`$STATE_DIRECTORY` (`~/.local/state/sonos-alarm-sync`) holds the token cache
and `owned-alarms.json`, which maps event ids to the alarms the service
created. Delete that file and the service loses track of its alarms: remove
them in the Sonos app too.

## Running locally

```sh
uv sync
uv run sonos-alarm-sync login         # once
uv run sonos-alarm-sync show          # the alarm events it can see, and how it reads them
uv run sonos-alarm-sync rooms         # Sonos rooms, favourites and alarms
uv run sonos-alarm-sync sync --dry-run
uv run sonos-alarm-sync sync
uv run pytest
```

## Layout

| File | Does |
|---|---|
| `graph.py` | MSAL device-code sign-in and Graph calendar reads (`calendarView` expands recurring events) |
| `model.py` | reads an alarm request out of an event |
| `plan.py` | decides what to create, update and delete (no network; most of the tests) |
| `sonos.py` | the speakers, through SoCo |
| `sync.py` | one run: read, plan, apply, tag |
