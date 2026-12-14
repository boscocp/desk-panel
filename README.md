# desk-panel

Turns a spare Android phone into a desk panel for your PC: clock, B3 quotes, crypto, FX and
weather, in a cyberpunk-neon skin — visible **only while the PC is powered on and logged in**.
When the PC shuts down, the phone screen sleeps.

The PC can be Windows, Linux or macOS, and the panel can follow up to three of them: it stays lit
while you are logged in at any one ([ADR 0016](docs/adr/0016-more-than-one-pc.md)). Built for a
Redmi Note 10 (Android 12, MIUI 14) lying in a landscape stand, powered from the PC's USB port.

![A screen capture of the neon panel: the clock, B3, FX and crypto with sparklines, the weather with the humidity, the mute buttons beside the volume bar, and the AGENDA card alerting three minutes before a meeting, with the bell, the orange border and the "!" (the meetings are illustrative)](docs/images/panel-screen.png)

![The spectrum bars over the speaker and mic buttons moving with the audio, beside the volume bar, in the full panel (captured from the browser with the fixture data, so the quotes, weather and meetings are illustrative)](docs/images/panel-spectrum.gif)

## Why this exists

USB ports stay energised in S5, so a phone on your desk never learns that the PC went away.
No web API can wake an Android screen, and the one off-the-shelf app that does this well
(Fully Kiosk) is paid and closed source. Glance, Macro Deck, Deckboard, station-dashboard and
IntraHub were all evaluated — none of them blank the display when the host disappears, which
is the entire requirement.

## How it works

```
┌─ Phone ────────────────────────────┐      ┌─ PC: Windows, Linux, macOS ───┐
│  MainActivity (Java)               │      │  server.py (stdlib only)      │
│   ├─ keeps screen on / lets sleep  │      │   ├─ GET /ping                │
│   ├─ PcPoller   ──── http:// ──────┼──────┼─▶ ├─ GET /quotes  → brapi.dev │
│   └─ DataPoller ──── http:// ──────┼──────┼─▶ └─ GET /weather → open-meteo│
│         │ evaluateJavascript       │      │                               │
│         ▼                          │      │  started by the login itself  │
│  WebView — assets from the APK,    │      │  ⇒ only answers while logged  │
│  no network of its own             │      │     in                        │
└────────────────────────────────────┘      └───────────────────────────────┘
```

Three decisions carry the design, and each has an ADR:

- **All network I/O is native.** The WebView is served over `https://` from inside the APK, so
  JavaScript calling a `http://` LAN address would be mixed content. Moving the fetch to Java
  removes the problem instead of working around it. ([ADR 0002](docs/adr/0002-native-owns-network-io.md))
- **The server is both the login signal and the data proxy.** It is started by the graphical
  login and dies with it (a Scheduled Task "At log on" on Windows, a systemd user unit bound to
  the graphical session on Linux, a LaunchAgent limited to the Aqua session on macOS), so it
  only answers while someone is logged in — which is exactly the signal we want
  ([ADR 0010](docs/adr/0010-login-signal-is-session-scoped.md)). Since it exists anyway, routing quotes through it keeps the API token off the phone.
  ([ADR 0004](docs/adr/0004-server-is-login-signal-and-proxy.md))
- **The screen follows the PC, and genuinely sleeps.** Its state is driven by whether the PC
  answers, never by a timeout, and "off" means the display really turns off rather than a
  black render with the backlight lit. ([ADR 0005](docs/adr/0005-real-screen-sleep.md))

The repository states these three as invariants in [CLAUDE.md](CLAUDE.md), because breaking any
one of them silently breaks the design.

## Quickstart

```bash
git clone <this repo> && cd desk-panel

# The panel, with mock data, in any browser. Double-click the file, or:
xdg-open web/index.html        # Linux
open web/index.html            # macOS
start web\index.html           # Windows
```

Opening that file needs **nothing installed** — no Python, no Node, no Docker, no phone. That is
the point, and [docs/RUNNING-LOCALLY.md](docs/RUNNING-LOCALLY.md) takes it from there in three
tiers by what you own. `make check`, the repository's headline command, is the next tier up and
wants Python, Node and Docker.

## Getting started

The Android toolchain runs entirely in Docker — no JDK and no Android SDK on the host
([ADR 0003](docs/adr/0003-containerized-toolchain.md)). See [docs/BUILD.md](docs/BUILD.md).

```bash
make check                                       # every suite that needs no phone
make apk                                         # the debug APK, in the container
python server/server.py                          # the PC half, in the foreground
make restart-server                              # after editing the config: it is read only at startup
```

Then install on the phone by browsing to `http://<pc-ip>:8777/app` — no cable, no adb.
[docs/PHONE-SETUP.md](docs/PHONE-SETUP.md) is what Android has to be told;
[docs/INSTALL-PHONE.md](docs/INSTALL-PHONE.md) is where those switches are on the one phone this
was built for.

## Documentation

| Document | What it covers |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | The full picture and the three invariants |
| [BUILD.md](docs/BUILD.md) | Containerised toolchain, building, signing |
| [RUNNING-LOCALLY.md](docs/RUNNING-LOCALLY.md) | From `git clone` to something moving, in three tiers by what you own |
| [REQUIREMENTS.md](docs/REQUIREMENTS.md) | The floors, where each is enforced, and the nearly-empty dependency list |
| [PHONE-SETUP.md](docs/PHONE-SETUP.md) | What the panel asks of Android, why, and how to verify each grant |
| [INSTALL-PHONE.md](docs/INSTALL-PHONE.md) | The same switches on the Redmi, under MIUI — one vendor's recipe |
| [CONTRIBUTING.md](CONTRIBUTING.md) | What the project accepts, why the code is laid out this way, and what will send a PR back |
| [SECURITY.md](SECURITY.md) | What to report privately, and what is a design decision rather than a vulnerability |
| [MAINTAINING.md](docs/MAINTAINING.md) | CI, the repository settings as commands, and what a PR needs before merge |
| [SERVER-SETUP.md](docs/SERVER-SETUP.md) | Login-scoped autostart on Windows, Linux and macOS; firewall, static IP, BIOS |
| [UPDATING.md](docs/UPDATING.md) | What to run after a pull, and why a restart is not optional |
| [DEVICE-CARE.md](docs/DEVICE-CARE.md) | Battery, heat and burn-in — and the honest limits |
| [TESTING.md](docs/TESTING.md) | Five test layers, and which of them install anything |
| [LOCAL-MODELS.md](docs/LOCAL-MODELS.md) | Driving the repo with a local model instead of Opus — which one, and its limits |
| [adr/](docs/adr/) | Decision records, including the options that were rejected |

Work is tracked as self-contained task files under [tasks/](tasks/), indexed by
[tasks/STATUS.md](tasks/STATUS.md).

## Status

Running on the desk it was built for. The panel, the screen following the PC and the two mute
buttons work on the target phone; the server has run against it from Linux, Windows and macOS,
and on Linux it starts by itself at every login. **On Windows, starting by itself at login failed
once and has not been diagnosed yet** (T3.8). Most other open rows in
[tasks/STATUS.md](tasks/STATUS.md) wait on hardware or a human step, such as a reboot test on the
phone or a logout watched from a second machine. That file is the index, and it says plainly
what has only ever run on one phone.

**Tried it on another phone?** That is the most useful thing you can send back, whether it worked
or not. Open an issue and pick the **Device report** form ([its questions](.github/ISSUE_TEMPLATE/device-report.yml));
[CONTRIBUTING.md](CONTRIBUTING.md) says what else the project accepts, and
[SECURITY.md](SECURITY.md) how to report anything private.

## Troubleshooting

### The panel stays black although a PC is on

Restarting the app does not help, and the phone's log repeats one line for every PC:

```
ping=err hosts=<pc-ip>:SocketTimeoutException,<pc-ip>:SocketTimeoutException self=<phone-ip>/24 gw=<router-ip>
```

The app is behaving correctly: it cannot reach any PC, so it reports offline and lets the screen
sleep. Before suspecting the code, check the network.

1. **Is the server answering?** On the PC, `curl http://localhost:8777/ping` should return
   `{"ok": true, ...}`. If it does, the server is fine and the problem is between the phone and
   the PC.
2. **Is the phone polling it?** The server logs every request with the caller's address (on macOS
   in `~/Library/Logs/desk-panel.log`). If the phone's requests stopped at some moment and never
   came back, the phone lost its way to the PC at that moment.
3. **Is the phone on the same network as the PC?** The `self=` and `gw=` on that line are the
   phone's own address and gateway. Compare them with the PC's, and with the router you expect
   the phone to be on. A different subnet is the answer, even when both show the same Wi-Fi
   name.

**Same Wi-Fi name, different subnet.** A mesh router can hand a device an address on a separate,
isolated subnet — a guest or IoT network — while it shows the same Wi-Fi name. A device there
reaches the internet and the router itself, but not the PCs on the main LAN. It can happen after
any Wi-Fi reconnection, with nothing changed on your side; this is what "it worked yesterday and
I changed nothing" usually means.

- **Fix now:** turn the phone's Wi-Fi off and on, check that it got an address on the PC's
  subnet, and reopen the app.
- **Prevent it:** in the router's LAN / DHCP settings, add a static IP binding (DHCP reservation)
  for the phone *and* for every PC in `PC_IP`. Bind by the MAC address each device uses on that
  network. Turn off any guest or IoT network you do not use, so there is nowhere else to land.
- **Do not** type the address into the router's *Internet* / WAN page. That page sets how the
  router itself reaches the internet; a LAN address there cuts the connection for everyone.

**A mesh satellite that came back as a router.** After a power cut, a satellite that boots
before the main unit can come up handing out its own subnet under the same Wi-Fi name. Seen on
2026-10-30 with a HUAWEI WiFi Mesh 3: the main unit on `192.168.3.1`, the phone on
`self=192.168.4.7/24 gw=192.168.4.1`, and the gateway's MAC was the satellite's. Clients on it
reached neither the PCs nor the internet. Power the satellite off and on with the main unit
already up; if it does it again, reset it and pair it again. A UPS on the modem and the mesh
stops the race from happening at all.

The server repairs the phone's half by itself when the phone is on its USB with debugging
allowed and `adb` is installed. If no PC has answered the phone for two minutes, according to
the phone's own log, it turns the phone's Wi-Fi off and on, at most once every ten minutes
([ADR 0026](docs/adr/0026-the-pc-brings-the-phone-back-to-the-lan.md)). Where to get `adb`:
- **macOS:** `brew install android-platform-tools`.
- **Arch and CachyOS:** `pacman -S android-tools`.
- **Windows:** extract the platform-tools zip into `tools/` in this repo. The zip holds a
  `platform-tools/` folder, so `adb.exe` lands in `tools/platform-tools/`. Nothing is
  installed.

`phone_wifi_watchdog = false` turns it off. The server log says what it did in lines starting
`wifi-watchdog:`.

**Private (randomized) MAC addresses.** A reservation only holds while the MAC stays the same.
Android keeps one random MAC per saved network, which is stable until you forget and re-add the
network; Wi-Fi → network → Privacy → *Use device MAC* makes it permanent. On macOS, set
*Private Wi-Fi address* to **Fixed** or **Off** for that network — **Rotating** breaks the
reservation. A PC on a cable keeps its real MAC under Windows and Linux by default, so one
reservation covers a dual-boot machine; on Wi-Fi, turn off *Random hardware addresses* in each
system.

**A PC behind another router.** With a mesh in router mode behind the ISP's router, the PC may
sit on the upstream network while the phone sits behind the mesh. That works — the phone reaches
it through the mesh — as long as the PC's reservation is made on **the router that hands out its
address**, not on the mesh. Each system on a dual-boot PC must also be on automatic (DHCP), not
a manually typed IP, or it overrides the reservation.

Any address change still means updating `PC_IP` and rebuilding the APK
([SERVER-SETUP.md](docs/SERVER-SETUP.md#static-ip)).

### The panel stays black, and the PC answers

The log says `ping=ok`, `state=online` and `screen=wake`, and then `wake=retry` every 30 s with
`overlay=denied` next to it. The PC is fine. Android is refusing to bring the panel up from the
background, because the app has lost **Display over other apps**. A reinstall resets it, and it
has also been seen to go away with no install. Grant it again and the next retry lights the
panel, with no hand on the phone:

```bash
adb shell appops set dev.bosco.deskpanel SYSTEM_ALERT_WINDOW allow
```

Or Settings → Apps → desk-panel → Other permissions → Display over other apps. The other
grants this needs are in [INSTALL-PHONE.md](docs/INSTALL-PHONE.md) step 4.

## Support

If the panel is useful on your desk, you can support its development through
[GitHub Sponsors](https://github.com/sponsors/boscocp).

## License

MIT
