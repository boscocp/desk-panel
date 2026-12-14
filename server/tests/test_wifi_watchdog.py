"""T4.17 -- the PC turns the phone's Wi-Fi off and on when the phone is lost.

No phone and no adb: the runner, the clock and the sleep are injected. What is
pinned is ADR 0026's two gates -- this server silent *and* the phone's own log
all `ping=err` -- because each one alone toggles a phone that is fine.
"""
import types
import unittest

from server import wifi_watchdog as wd
from server.server import App, route

SERIAL = "303f1f9c"
DEVICES_ONE = f"List of devices attached\n{SERIAL}\tdevice\n\n"
PHONE_NOW = 1797259345.0


def logcat(*outcomes, every=18.0):
    """`logcat -v epoch` lines ending at PHONE_NOW, oldest first."""
    lines = []
    for i, outcome in enumerate(reversed(outcomes)):
        stamp = PHONE_NOW - i * every
        tail = ("ping=err hosts=192.168.3.97:SocketTimeoutException "
                "self=192.168.4.57/24 gw=192.168.4.1") if outcome == "err" else \
            f"ping={outcome} host=192.168.3.97"
        lines.append(f"         {stamp:.3f} 28537 28649 I DeskPanel: {tail}")
    return "\n".join(reversed(lines)) + "\n"


class FakeAdb:
    def __init__(self, devices=DEVICES_ONE, log="", fail=None):
        self.devices, self.log, self.fail = devices, log, fail
        self.calls = []

    def __call__(self, argv, timeout=None):
        args = argv[1:]
        self.calls.append(args)
        if self.fail:
            return types.SimpleNamespace(returncode=1, stdout="", stderr=self.fail)
        if args == ["devices"]:
            out = self.devices
        elif args[-2:] == ["date", "+%s"]:
            out = f"{PHONE_NOW:.0f}\r\n"
        elif "logcat" in args:
            out = self.log
        else:
            out = ""
        return types.SimpleNamespace(returncode=0, stdout=out, stderr="")

    def toggles(self):
        return [a[-1] for a in self.calls if a[-3:-1] == ["svc", "wifi"]]


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def watchdog(adb, clock, last_ping=None, lines=None, sleeps=None):
    lines = [] if lines is None else lines
    sleeps = [] if sleeps is None else sleeps
    return wd.Watchdog("adb", lambda: last_ping, runner=adb, clock=clock,
                       sleep=sleeps.append, log=lines.append)


class FindAdbTests(unittest.TestCase):
    def test_a_configured_path_is_used_only_if_it_exists(self):
        self.assertEqual(wd.find_adb("/opt/adb", exists=lambda p: True), "/opt/adb")
        self.assertIsNone(wd.find_adb("/opt/adb", exists=lambda p: False,
                                      which=lambda n: "/usr/bin/adb"))

    def test_path_comes_before_the_repo_copy(self):
        self.assertEqual(wd.find_adb(which=lambda n: "/usr/bin/adb", exists=lambda p: True),
                         "/usr/bin/adb")

    def test_on_windows_the_repo_copy_is_adb_exe_under_tools(self):
        # ADR 0003: platform-tools extracted into tools/, nothing installed.
        seen = []
        found = wd.find_adb(which=lambda n: None,
                            exists=lambda p: seen.append(p) or True, platform="win32")
        self.assertTrue(found.replace("\\", "/").endswith("tools/platform-tools/adb.exe"))

    def test_none_when_there_is_no_adb_anywhere(self):
        self.assertIsNone(wd.find_adb(which=lambda n: None, exists=lambda p: False))


class OneDeviceTests(unittest.TestCase):
    def test_one_authorised_phone(self):
        self.assertEqual(wd.one_device(DEVICES_ONE), (SERIAL, None))

    def test_no_phone(self):
        serial, reason = wd.one_device("List of devices attached\n\n")
        self.assertIsNone(serial)
        self.assertIn("no phone", reason)

    def test_an_unauthorised_phone_is_named_not_used(self):
        serial, reason = wd.one_device(f"List of devices attached\n{SERIAL}\tunauthorized\n")
        self.assertIsNone(serial)
        self.assertIn("unauthorized", reason)

    def test_two_phones_are_refused_rather_than_guessed(self):
        serial, reason = wd.one_device(f"List of devices attached\n{SERIAL}\tdevice\nabc\tdevice\n")
        self.assertIsNone(serial)
        self.assertIn("2 phones", reason)


class PhoneIsLostTests(unittest.TestCase):
    def lost(self, text):
        return wd.phone_is_lost(wd.ping_results(text), PHONE_NOW)

    def test_only_failed_pings_for_the_window_is_lost(self):
        self.assertTrue(self.lost(logcat("err", "err", "err", "err")))

    def test_one_answer_from_any_pc_is_not_lost(self):
        # ADR 0022: the phone may be reaching another PC while this one is silent.
        self.assertFalse(self.lost(logcat("err", "err", "ok", "err")))
        self.assertFalse(self.lost(logcat("err", "err", "idle", "err")))

    def test_too_few_lines_is_not_evidence(self):
        self.assertFalse(self.lost(logcat("err", "err")))

    def test_an_app_that_logs_nothing_is_not_a_lost_phone(self):
        self.assertFalse(self.lost(""))

    def test_failures_older_than_the_window_do_not_count(self):
        old = logcat("err", "err", "err", every=200.0)
        self.assertFalse(self.lost(old))

    def test_lines_that_are_not_pings_are_ignored(self):
        text = logcat("err", "err", "err") + f"  {PHONE_NOW:.3f} 1 1 I DeskPanel: battery=100\n"
        self.assertTrue(self.lost(text))


class WatchdogTests(unittest.TestCase):
    def test_a_recent_ping_means_adb_is_never_run(self):
        adb, clock = FakeAdb(log=logcat("err", "err", "err")), Clock()
        dog = watchdog(adb, clock, last_ping=clock.now - 5)
        self.assertEqual(dog.check(), "pinged")
        self.assertEqual(adb.calls, [], "a healthy desk ran adb")

    def test_silent_and_lost_turns_wifi_off_then_on(self):
        adb, clock, sleeps, lines = FakeAdb(log=logcat("err", "err", "err")), Clock(), [], []
        dog = watchdog(adb, clock, last_ping=clock.now - 300, lines=lines, sleeps=sleeps)
        self.assertEqual(dog.check(), "toggled")
        self.assertEqual(adb.toggles(), ["disable", "enable"])
        self.assertEqual(sleeps, [wd.OFF_FOR_S])
        self.assertTrue(all(a[:2] == ["-s", SERIAL] for a in adb.calls[1:]),
                        "a command after `devices` did not name the phone")
        self.assertIn("turning its Wi-Fi off and on", lines[-1])

    def test_silent_but_not_lost_leaves_the_phone_alone(self):
        adb, clock = FakeAdb(log=logcat("ok", "ok", "ok")), Clock()
        dog = watchdog(adb, clock, last_ping=clock.now - 300)
        self.assertEqual(dog.check(), "not-lost")
        self.assertEqual(adb.toggles(), [])

    def test_never_pinged_counts_from_startup(self):
        adb, clock = FakeAdb(log=logcat("err", "err", "err")), Clock()
        dog = watchdog(adb, clock, last_ping=None)
        self.assertEqual(dog.check(), "pinged", "acted before the phone had a chance to ping")
        clock.now += wd.SILENT_S
        self.assertEqual(dog.check(), "toggled")

    def test_after_a_toggle_it_waits_out_the_cooldown(self):
        adb, clock = FakeAdb(log=logcat("err", "err", "err")), Clock()
        dog = watchdog(adb, clock, last_ping=clock.now - 300)
        dog.check()
        clock.now += wd.COOLDOWN_S - 1
        self.assertEqual(dog.check(), "cooldown")
        clock.now += 1
        self.assertEqual(dog.check(), "toggled")
        self.assertEqual(adb.toggles(), ["disable", "enable"] * 2)

    def test_no_phone_on_adb_is_said_once_not_every_minute(self):
        adb = FakeAdb(devices="List of devices attached\n\n")
        clock, lines = Clock(), []
        dog = watchdog(adb, clock, last_ping=clock.now - 300, lines=lines)
        self.assertEqual(dog.check(), "no-device")
        clock.now += 60
        dog.check()
        self.assertEqual(len(lines), 1)
        self.assertIn("no phone on adb", lines[0])

    def test_adb_failing_is_logged_once_and_does_not_raise(self):
        adb, clock, lines = FakeAdb(fail="daemon not running"), Clock(), []
        dog = watchdog(adb, clock, last_ping=clock.now - 300, lines=lines)
        self.assertEqual(dog.check(), "adb-failed")
        dog.check()
        self.assertEqual(len(lines), 1)
        self.assertIn("daemon not running", lines[0])

    def test_a_missing_adb_binary_is_a_logged_failure_not_a_crash(self):
        def missing(argv, timeout=None):
            raise FileNotFoundError(2, "No such file", argv[0])

        clock, lines = Clock(), []
        dog = wd.Watchdog("adb", lambda: clock.now - 300, runner=missing, clock=clock,
                          sleep=lambda s: None, log=lines.append)
        self.assertEqual(dog.check(), "adb-failed")


class FromConfigTests(unittest.TestCase):
    def test_off_in_config_is_off(self):
        self.assertIsNone(wd.from_config({"phone_wifi_watchdog": False}, lambda: None,
                                         log=lambda line: None, finder=lambda c: "adb"))

    def test_on_without_adb_says_so_and_stays_off(self):
        lines = []
        self.assertIsNone(wd.from_config({}, lambda: None, log=lines.append,
                                         finder=lambda c: None))
        self.assertIn("no adb", lines[0])

    def test_on_with_adb_is_a_watchdog(self):
        dog = wd.from_config({}, lambda: None, log=lambda line: None, finder=lambda c: "/x/adb")
        self.assertEqual(dog.adb, "/x/adb")


class PingRecordsItselfTests(unittest.TestCase):
    def test_answering_ping_stamps_the_app(self):
        clock = Clock(42.0)
        app = App({"quotes": [], "fx": [], "crypto": []}, clock=clock)
        self.assertIsNone(app.last_ping)
        route("GET", "/ping", app=app)
        self.assertEqual(app.last_ping, 42.0)


if __name__ == "__main__":
    unittest.main()
