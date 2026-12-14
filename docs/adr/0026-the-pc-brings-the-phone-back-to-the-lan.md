# 0026 — The PC brings the phone back to the LAN

Status: accepted · 2026-12-14 (T4.17)
Builds on [ADR 0003](0003-containerized-toolchain.md) for where `adb` lives on each
host, and on T4.13, which made a lost phone say where it is.

## Context

After a power cut, a HUAWEI Mesh 3 satellite can boot before the main unit and come back as a
router of its own, under the same Wi-Fi name. The phone takes an address from it on a subnet
from which no PC answers (`192.168.4.x` against a LAN on `192.168.3.x`). It stays there until
its Wi-Fi reconnects. The panel stays dark, correctly, because no PC answers. This happened on
2026-10-30 (T4.13) and again on 2026-12-14. Both times the fix was turning the phone's Wi-Fi off
and on, and both times it waited for someone to notice.

The app cannot do this for itself. Since Android 10, `WifiManager.setWifiEnabled`, `disconnect`
and `reconnect` always fail for an app targeting API 29 or newer. Ours targets 36. The
exemptions are device owners, profile owners and system apps. Making the app a device owner
needs every account removed from the phone, and undoing it usually means a factory reset.

`adb shell svc wifi disable` / `enable` does it, and the phone is on the PC's USB with
debugging allowed.

## Decision

- **The server runs the watchdog** (`server/wifi_watchdog.py`), on a daemon thread. It lives and
  dies with the login like the rest of the server (invariant 2), on Windows, macOS and Linux,
  with no launcher of its own. Nothing here acts while nobody is logged in, which is also when
  the panel should be dark.
- **Two gates, both required:**
  - this server has not answered `/ping` for 120 s, so a panel pinging this server never
    makes it run adb. With two PCs, the one the panel is not using checks the phone's log once
    a minute and finds `ping=ok`;
  - every `ping=` line in the phone's log for the last 120 s is `ping=err`, and there are at
    least three. With two PCs the phone may be reaching the other one
    ([ADR 0022](0022-the-first-pc-comes-first.md)), and that logs `ping=ok`. An app that is
    not running logs nothing. Neither of those is a Wi-Fi problem.
- **Off, three seconds, on, run by the phone.** One `adb shell` call starts
  `nohup sh -c 'svc wifi disable; sleep 3; svc wifi enable' &` and returns at once. Sent as two
  calls, a `disable` that cut the adb session would lose the `enable`, and the phone would keep
  Wi-Fi off, which no app can undo. Then a ten-minute cooldown, stamped before the attempt, so a
  network that is broken for some other reason, or an attempt that fails, costs one try per ten
  minutes, not one per check.
- **Exactly one phone, on USB.** None, an unauthorised one, two, or one on adb over the network
  (`ip:port`, `._adb-tls-connect._tcp`) are each said once per episode and left alone. Toggling
  the wrong phone is not a fix, and a disable over wireless adb cuts the connection it runs on.
- **`adb` comes from `adb` in config, then `PATH`, then `tools/platform-tools/`, then the
  package managers' places.** `tools/platform-tools/` is ADR 0003's place on Windows: the
  platform-tools zip extracted into the repo, nothing installed. macOS and Linux get adb from
  their package managers, and the server looks in `/opt/homebrew/bin` and `/usr/local/bin`
  (macOS) or `/usr/bin` and `/usr/local/bin` (Linux) itself. A LaunchAgent runs with launchd's
  `/usr/bin:/bin:/usr/sbin:/sbin`, so the first startup after the merge said "no adb" on a Mac
  that had it.
- **On by default** (`phone_wifi_watchdog = true`). Without adb it does nothing, and startup says
  so. With no phone on adb, the first check says so, once.

## Consequences

- The dark morning after a power cut ends about three minutes after the owner logs in, instead
  of when someone notices.
- It treats the symptom. The cause is the satellite's boot race. A UPS on the modem and the mesh,
  or a satellite that cannot act as a router, still removes it.
- It needs the phone on USB to a PC with adb. A phone that only charges from a wall plug gets
  nothing from this.
- A server that is up but unreachable from the phone for another reason looks the same from the
  phone's log: a firewall that drops the port, or a `Host` it refuses with 421. The gate is "no
  PC answered", not "the subnet is wrong". The phone gets a reconnect every ten minutes for as
  long as that lasts. The cooldown bounds the cost, and the log says what it did.

## Alternatives considered

- **The app toggles Wi-Fi itself.** Refused by Android 10+ for a normal app, as above.
- **Device owner.** Works, but needs every account off the phone and is hard to undo.
- **Compare subnets instead of reading the phone's log.** A PC behind a second router (README,
  "A PC behind another router") is on a different subnet while everything works. And the
  standard library can name the server's interfaces (`socket.if_nameindex`) but cannot read
  their addresses and prefixes portably.
- **A separate script and launcher per OS.** Three more things to install and keep in step,
  for a check the server process can already run while the session is up.
