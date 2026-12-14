"""The PC turns the phone's Wi-Fi off and on when the phone is lost on the LAN.

ADR 0026. After a power cut a mesh satellite can come back as a router of its
own, under the same Wi-Fi name, and hand the phone an address on a subnet from
which no PC answers (T4.13: `192.168.4.x` against a LAN on `192.168.3.x`). The
phone stays there until its Wi-Fi reconnects, and the panel stays dark --
correctly, since no PC answers. Turning Wi-Fi off and on fixes it, and since
Android 10 an app cannot do that for itself: `WifiManager.setWifiEnabled`
always fails for an app targeting API 29 or newer unless it is a device owner.
`adb shell svc wifi` can, and the PC the phone is plugged into has adb.

Two gates, each closing a way of toggling a phone that is fine:

- **This server has not been pinged for `SILENT_S`.** A healthy panel pings
  every few seconds, so a healthy desk never runs adb at all. Not enough on
  its own: with two PCs the phone may be pinging the other one (ADR 0022).
- **The phone's own log says no PC answered.** Every `ping=` line in the last
  `SILENT_S` is `ping=err`, and there are at least `MIN_ERRORS` of them. The
  app logs one per cycle, so a phone that reaches any PC logs `ping=ok` or
  `ping=idle`, and an app that is not running logs nothing -- neither is a
  Wi-Fi problem, and neither is touched.

After a toggle it waits `COOLDOWN_S` before it may toggle again, so a network
that is broken for some other reason costs one reconnect per cooldown, not one
per check. Everything that talks to a process is injected: the tests run with
no phone and no adb.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time

PACKAGE = "dev.bosco.deskpanel"
CHECK_EVERY_S = 60
SILENT_S = 120
MIN_ERRORS = 3
COOLDOWN_S = 600
# Between `svc wifi disable` and `enable`: long enough for the supplicant to
# drop the association, so the enable is a fresh DHCP rather than a no-op.
OFF_FOR_S = 3
ADB_TIMEOUT_S = 15

REPO = pathlib.Path(__file__).resolve().parent.parent


def find_adb(configured="", which=shutil.which, exists=os.path.isfile, platform=None):
    """The adb to use, or None.

    The configured path first, then `PATH`, then `tools/platform-tools/` in
    this repo -- where ADR 0003 puts it on a Windows host, extracted from the
    zip rather than installed.
    """
    if configured:
        return configured if exists(configured) else None
    found = which("adb")
    if found:
        return found
    name = "adb.exe" if (platform or sys.platform).startswith("win") else "adb"
    bundled = REPO / "tools" / "platform-tools" / name
    return str(bundled) if exists(str(bundled)) else None


def one_device(devices_output):
    """The serial of the single authorised device in `adb devices`, or a reason.

    Returns `(serial, None)` or `(None, reason)`. More than one is refused
    rather than guessed: toggling the wrong phone's Wi-Fi is not a fix.
    """
    ready, other = [], []
    for line in devices_output.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2:
            continue
        (ready if parts[1] == "device" else other).append(f"{parts[0]} ({parts[1]})")
    if len(ready) == 1:
        return ready[0].split()[0], None
    if ready:
        return None, f"{len(ready)} phones on adb, not choosing one"
    if other:
        return None, "phone on adb but not usable: " + ", ".join(other)
    return None, "no phone on adb"


def ping_results(logcat_output):
    """`[(epoch_seconds, ok)]` for every `ping=` line in `logcat -v epoch` output."""
    results = []
    for line in logcat_output.splitlines():
        marker = line.find(" DeskPanel: ping=")
        if marker < 0:
            continue
        try:
            stamp = float(line.split()[0])
        except (IndexError, ValueError):
            continue
        outcome = line[marker + len(" DeskPanel: ping="):].split(" ", 1)[0]
        results.append((stamp, outcome != "err"))
    return results


def phone_is_lost(results, phone_now, silent_s=SILENT_S, min_errors=MIN_ERRORS):
    """Pure: whether the phone's log says no PC has answered for `silent_s`.

    Only lines inside the window count. Fewer than `min_errors` of them is
    "not enough evidence" -- including none at all, which is an app that is
    not running, not a phone that is lost.
    """
    recent = [ok for stamp, ok in results if phone_now - stamp <= silent_s]
    return len(recent) >= min_errors and not any(recent)


def _default_runner(argv, timeout=ADB_TIMEOUT_S):
    # No console window under a Scheduled Task on Windows, as in actions.py.
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Watchdog:
    """One check per `CHECK_EVERY_S`, on a daemon thread, while the server runs.

    `last_ping` is a callable returning the monotonic instant of the latest
    `/ping` this server answered, or None for never. The server dies with the
    login (invariant 2) and the thread with the server, so nothing here acts
    while nobody is logged in -- which is also when the panel should be dark.
    """

    def __init__(self, adb, last_ping, runner=None, clock=time.monotonic,
                 sleep=time.sleep, log=None):
        self.adb = adb
        self.last_ping = last_ping
        self.runner = runner or _default_runner
        self.clock = clock
        self.sleep = sleep
        self.log = log or (lambda line: print(line, file=sys.stderr))
        self.started = clock()
        self.toggled_at = None
        self._said = None

    def _adb(self, *args):
        done = self.runner([self.adb, *args])
        if done.returncode != 0:
            raise RuntimeError(f"adb {' '.join(args)} exited {done.returncode}: "
                               f"{(done.stderr or '').strip()[:200]}")
        return done.stdout

    def _say_once(self, line):
        # A state that lasts all day is one line, not one per minute.
        if line != self._said:
            self._said = line
            self.log(line)

    def check(self):
        """One decision. Returns what it did, for the log and the tests."""
        now = self.clock()
        pinged = self.last_ping()
        if now - (pinged if pinged is not None else self.started) < SILENT_S:
            return "pinged"
        if self.toggled_at is not None and now - self.toggled_at < COOLDOWN_S:
            return "cooldown"
        try:
            serial, reason = one_device(self._adb("devices"))
            if serial is None:
                self._say_once(f"wifi-watchdog: no ping for {SILENT_S}s; {reason}")
                return "no-device"
            phone_now = float(self._adb("-s", serial, "shell", "date", "+%s").strip())
            since = f"{phone_now - SILENT_S:.0f}.0"
            log = self._adb("-s", serial, "logcat", "-d", "-v", "epoch", "-T", since,
                            "-s", "DeskPanel:I")
            if not phone_is_lost(ping_results(log), phone_now):
                self._say_once("wifi-watchdog: no ping here, but the phone is not "
                               "lost (it reaches another PC, or the app is not running)")
                return "not-lost"
            self.log(f"wifi-watchdog: the phone has reached no PC for {SILENT_S}s; "
                     f"turning its Wi-Fi off and on ({serial})")
            self._adb("-s", serial, "shell", "svc", "wifi", "disable")
            self.sleep(OFF_FOR_S)
            self._adb("-s", serial, "shell", "svc", "wifi", "enable")
            self.toggled_at = self.clock()
            self._said = None
            return "toggled"
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            self._say_once(f"wifi-watchdog: adb failed: {exc}")
            return "adb-failed"

    def run_forever(self):
        while True:
            self.sleep(CHECK_EVERY_S)
            try:
                self.check()
            except Exception as exc:  # noqa: BLE001 - a bug here must not end the thread
                self.log(f"wifi-watchdog: unexpected {type(exc).__name__}: {exc}")

    def start(self):
        threading.Thread(target=self.run_forever, name="wifi-watchdog", daemon=True).start()


def from_config(config, last_ping, log=None, finder=find_adb):
    """A started-ready Watchdog, or None with the reason said once at startup."""
    log = log or (lambda line: print(line, file=sys.stderr))
    if not config.get("phone_wifi_watchdog", True):
        return None
    adb = finder(config.get("adb", ""))
    if adb is None:
        where = config.get("adb") or "PATH or tools/platform-tools/"
        log(f"notice: phone_wifi_watchdog is on but stays off: no adb in {where}")
        return None
    log(f"notice: wifi watchdog on: if the phone reaches no PC for {SILENT_S}s, "
        f"{adb} turns its Wi-Fi off and on")
    return Watchdog(adb, last_ping, log=log)
