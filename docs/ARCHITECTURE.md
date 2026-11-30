# Architecture

## The problem

A phone on a desk, powered from the PC's USB port, cannot tell when the PC goes away. USB rails
stay energised in S5, so the battery API reports "charging" with the machine fully shut down.
Any signal derived from power is wrong before it starts.

Meanwhile no web API can wake a sleeping Android screen. That single fact is why this is a
native app and not a web page.

## Shape

```
┌─ Redmi Note 10 (Android 12) ───────┐      ┌─ Windows 11 ──────────────────┐
│                                    │      │                               │
│  MainActivity (Java)               │      │  server.py (stdlib only)      │
│   ├─ screen state ◀── PcState      │      │   ├─ GET /ping                │
│   ├─ PcPoller   ──── http:// ──────┼──────┼─▶ ├─ GET /quotes  → brapi.dev │
│   └─ DataPoller ──── http:// ──────┼──────┼─▶ ├─ GET /weather → open-meteo│
│         │                          │      │   ├─ GET /app     (the APK)   │
│         │ evaluateJavascript       │      │   └─ POST /action/{id} (mute) │
│         ▼                          │      │                               │
│  WebView                           │      │  Scheduled Task "At log on"   │
│   https://appassets.android…       │      │  ⇒ answers only while a user  │
│   assets from the APK              │      │     is logged in              │
│   no network of its own            │      │                               │
└────────────────────────────────────┘      └───────────────────────────────┘
                                              brapi token and calendar
                                              refresh tokens live here,
                                              and only here
```

## The three invariants

### 1. JavaScript never calls `fetch`

`WebViewAssetLoader` serves the panel from `https://appassets.androidplatform.net/`. A
`fetch()` from that origin to `http://<pc-ip>:8777` is mixed content, and Android's own guidance
advises against `MIXED_CONTENT_ALWAYS_ALLOW`.

Rather than weaken the WebView, the network moves to Java. `PcPoller` and `DataPoller` use
`HttpURLConnection`; results arrive in the page through `window.onPcState()` and
`window.onData()`. `MIXED_CONTENT_NEVER_ALLOW` stays set, and cleartext is permitted for
exactly one address in `network_security_config.xml`.

Consequence worth naming: the WebView becomes pure presentation, which is what makes it
testable in a plain browser with `web/js/mock.js`.

See [ADR 0002](adr/0002-native-owns-network-io.md).

### 2. The server is the login signal

A Scheduled Task with an "At log on" trigger runs inside the user's session. "It answers" and
"a user is logged in" are therefore the same statement. A Windows Service would have the same
uptime and the wrong meaning.

Because the server has to exist anyway, the data goes through it too. The brapi token stays on
the PC; tickers and city become server config, so changing what the panel shows never means
rebuilding the APK.

See [ADR 0004](adr/0004-server-is-login-signal-and-proxy.md).

### 3. Screen state follows PC state, never a timeout

- Online: hold `FLAG_KEEP_SCREEN_ON`.
- Offline: clear it, let Android sleep the screen.
- Back online: `setTurnScreenOn(true)` with `setShowWhenLocked(true)`.

Documented fallback if MIUI proves unreliable at waking: `screenBrightness = 0f` plus a black
render. On AMOLED that is nearly indistinguishable from off, but it is not off, and the display
keeps drawing power.

See [ADR 0005](adr/0005-real-screen-sleep.md).

## Data flow

1. `PcPoller` hits `/ping` every 2s while online, backing off to 15s while offline. It is owned
   by `PanelService`, a foreground service, and not by the Activity: the screen going out stops
   the Activity, and a loop that stopped with it could never notice the PC coming back
   ([ADR 0014](adr/0014-poll-loop-outlives-the-screen.md)).
2. Transitions drive `PcState`, a plain class with no Android imports — which is why it is unit
   tested on the JVM.
3. `PcState` changes do three things: log `state=`, take or drop the offline wake lock, and hand
   the transition to `MainActivity`, which sets the screen state and calls `window.onPcState()`.
   Coming back online the service also raises the Activity, because `setTurnScreenOn` fires when
   the window becomes visible and nothing else would make it.
4. While online, `DataPoller` hits `/quotes` and `/weather` on their own slower intervals and
   pushes results through `window.onData()`. While offline it is paused entirely.
5. `web/js/app.js` takes the payload, `web/js/host.js` hands it to the theme named by the PC's
   `theme` config key, and `web/themes/<name>/theme.js` builds the markup. Core holds no
   element, id or class name; all formatting lives in `web/js/format.js` as pure functions,
   which themes share. See [THEMING.md](THEMING.md).
6. Every transition emits a logcat marker on the `DeskPanel` tag. The E2E suite asserts on
   those, because Android exposes no documented way to read screen state
   ([ADR 0009](adr/0009-testing-strategy.md)).

## Validated parameters

| Item | Value | Source |
|---|---|---|
| `compileSdk` / `targetSdk` | 36 | [Play target API requirements](https://developer.android.com/google/play/requirements/target-sdk) |
| `minSdk` | 26 (device is API 31) | — |
| Local assets | `WebViewAssetLoader` + `AssetsPathHandler`, `androidx.webkit` | [docs](https://developer.android.com/develop/ui/views/layout/webapps/load-local-content) |
| Brightness | `WindowManager.LayoutParams.screenBrightness`; `-1f` system, `0f` minimum; window-scoped, no permission | [reference](https://developer.android.com/reference/android/view/WindowManager.LayoutParams) |
| Cleartext | `network_security_config.xml`, `domain-config` scoped to the PC IP | [Network Security Config](https://developer.android.com/privacy-and-security/security-config) |
| Weather | Open-Meteo, no key, CORS `*`, 10k req/day | [terms](https://open-meteo.com/en/terms) |
| Quotes | brapi.dev, 1,000 req per 30 days on a free key (measured 2026-11-30; the FAQ says 15,000); token required beyond four sample tickers, and `brapi_token` may list a spare (T3.15) | [pricing](https://brapi.dev/pricing) |
| Google Calendar | calendarList, then events.list on each shown calendar; scopes `calendar.events.readonly` + `calendar.calendarlist.readonly` (ADR 0019); 600 req/min per user | [quota](https://developers.google.com/workspace/calendar/api/guides/quota) |
| Microsoft Graph | calendarView on the default calendar, `Calendars.ReadBasic`; 429 with `Retry-After` when throttled | [throttling](https://learn.microsoft.com/en-us/graph/throttling) |

## Calendars

The AGENDA card shows the owner's next meeting from Google Calendar and Microsoft Outlook
(T9.1, [ADR 0017](adr/0017-calendars-are-personal-data.md)). It is the first data on the panel
that is personal, so it has rules the market cards do not:

- **Read-only.** Google `calendar.events.readonly` and `calendar.calendarlist.readonly`, every
  calendar the owner shows (ADR 0019); Microsoft `Calendars.ReadBasic`, the default calendar. `oauth.check_scope` refuses any broader grant, and a guard test fails
  the build if `server/` names a scope outside that allowlist.
- **OAuth runs on the PC.** Google uses a loopback redirect with PKCE, and Microsoft uses the
  device code flow; `server/calendar_login.py` runs both. Refresh tokens live in
  `server/calendar-tokens.json` (0600, gitignored, written atomically), never in `config.toml`
  and never in the APK.
- **The server filters before it sends.** Declined and cancelled events never leave the PC,
  and the payload carries at most five `{start, end, allDay, source, title?}` entries.
- **Every route checks `Host` first** and answers 421 unless it is an IP literal, `localhost`
  or a name in `allowed_hosts`. This closes DNS rebinding, which would otherwise let any web
  page the owner visits read `/quotes`.
- **Failure is per account and never stale.** `failed` names the account and says whether it
  needs `reconnect` or is `unavailable`.

## Shortcut buttons

`POST /action/{id}` is implemented for two actions, `mute-audio` and `mute-mic`
(T8.1, [ADR 0015](adr/0015-the-panel-can-act-on-the-pc.md)). It is the only route that changes
the machine the server runs on, and the server has no authentication — so the shape it was
reserved with is the shape that makes it defensible:

- the request carries **an id and nothing else**, never a command, a path or an argument;
- the catalogue of what an id runs lives in **code**, in `server/actions.py`; `config.toml` only
  says which entries are **enabled** and can never add one;
- every entry is a **toggle that is safe to repeat**, because anyone who can reach the port can
  repeat it. `shutdown`, `sleep` and `lock` are deliberately absent.

The earlier sketch had `id` map to "a Steam URI or an executable path" from config. That was
dropped: a config that can name a path is a remote shell with extra steps, and it moves the
security argument out of the reviewed repository into an untracked file nobody reads.

**The buttons themselves are T8.2**, still to build. `#shortcuts` has been in the sidebar since
T6.1, empty on purpose. The page cannot make the request (invariant 1), so a tap crosses into
Java through the app's first *inbound* bridge — a `@JavascriptInterface` that matches the id
against a set Java already knows and never concatenates it into a URL, which is this rule made
again on the other side of the wire.
