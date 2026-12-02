# Installing on the Redmi, under MIUI

**This is one vendor's recipe on one phone.** Target device: Redmi Note 10, Android 12,
MIUI 14.0.9, AMOLED 2400x1080, used in landscape.

The platform half — what the panel asks of Android, why, and how to verify each grant from
`adb` — is [PHONE-SETUP.md](PHONE-SETUP.md), and it is the one to read first and the one to hand
to somebody with a different phone. Everything below is either a menu path that exists only in
this skin, or a number read off this device. Where a step has a platform equivalent, it links to
it rather than explaining it again.

Read the two together. Roughly: the other document says *what* has to be true, this one says
where the switch is on a Xiaomi.

## Installing without a cable

The PC server serves the APK. From the phone's browser:

```
http://<pc-ip>:8777/
```

That page has one link, which is `/app` — worth a bookmark, because a host and a port is less
to type on a phone than a host, a port and a path. `/app` serves **the newest `.apk` in
`out/`**, by modification time: `out/` holds `app-debug.apk` and `desk-panel-release.apk` side
by side, and the one you want is whichever was built last, not whichever sorts first. If
nothing has been built the route answers 404 with the build command in it, rather than an empty
page that reads like the server is broken.

Download, then install. The browser asks for permission to install once.

**Vendor detail:** this deliberately avoids `adb install` over USB, which on this skin requires
enabling *USB debugging (Security settings)* — a separate toggle from the standard one, which
wants a Xiaomi account and sometimes imposes a waiting period on new accounts. The browser route
sidesteps all of it. On a stock Android build neither toggle exists and either route is fine.

## The APK is built for one PC address

Unchanged from [PHONE-SETUP.md](PHONE-SETUP.md#the-apk-is-built-for-one-pc-address), and worth
repeating only for the check: the phone and the PC need not share a subnet — on the development
network they do not, and routing between them works. `adb shell ping -c 3 <PC_IP>` is the test.

## The settings that decide whether this works at all

These are not optional polish. Without them the system will kill the app within hours and it
will look like a bug in the code.

1. **Autostart** — Settings → Apps → Manage apps → desk-panel → **Autostart on**.
   Without it MIUI does not deliver `BOOT_COMPLETED`, and the app does not come back after a
   reboot. **This list is the vendor's and has no AOSP equivalent.** It only allows the start.
   The app's own boot receiver makes it ([ADR 0025](adr/0025-the-app-starts-itself-at-boot.md)).
   Before that receiver existed, Autostart was on, the phone rebooted, and the app never ran.
   **Do not clear the app from recents or force-stop it**: a force-stopped app receives no
   `BOOT_COMPLETED` until it is opened by hand (`stopped=true` in `dumpsys package`).

2. **Battery saver → No restrictions** — same screen, Battery saver → **No restrictions**.
   The vendor battery manager will otherwise freeze the Activity and the panel silently stops
   updating. **This is the vendor's own list and it is not Android's** — see step 6, which is a
   different exemption on a different list and is the one the sparse offline alarm depends on.
   Doing this one does not do that one, and they are confused constantly.

3. **Lock in recents** — open the app switcher, pull the app card down to lock it. Reduces the
   chance of the system reclaiming it under memory pressure. Vendor behaviour.

4. **Show on Lock screen** — same screen, Other permissions → **Show on Lock screen**, and
   **Display pop-up windows while running in the background** with it. Both are vendor
   permissions with no AOSP equivalent.

   This is what lets the panel come back on its own. When the PC returns, the service raises the
   Activity so `setTurnScreenOn` can fire ([ADR 0014](adr/0014-poll-loop-outlives-the-screen.md));
   without this permission the system refuses it and says so in logcat —
   `MIUILOG- Show when locked PermissionDenied pkg : dev.bosco.deskpanel` — while everything
   else looks perfect: `state=online` and `screen=wake` are both logged, and the screen stays
   dark. Measured on the device, 2026-09-19.

   **Display over other apps** as well, from Settings → Apps → desk-panel → Other permissions,
   or straight to the toggle with
   `adb shell am start -a android.settings.action.MANAGE_OVERLAY_PERMISSION -d package:dev.bosco.deskpanel`.
   **Not with `adb shell appops set`**: see "An adb grant does not last" below. Unlike the two
   above, this one is AOSP's. It lets a service that the watchdog revived
   ([ADR 0023](adr/0023-a-watchdog-brings-the-service-back.md)) open the panel when no task is
   left to raise. Without it, Android 12 logs `Abort background activity starts` and the panel
   stays dark with `state=online` logged and no `screen=wake`. Measured 2026-10-13.

   **It can also disappear with no install.** On 2026-10-23 it was `ignore` on a phone last
   installed on 10-19, and a wake after 70 minutes dark was refused. The app logs
   `overlay=denied` on every wake request that finds it missing, and retries a refused wake
   every 30 s with `wake=retry` (ADR 0024). Check it with
   `adb shell appops get dev.bosco.deskpanel SYSTEM_ALERT_WINDOW`.

5. **Stay awake OFF** — Developer options → **Stay awake** must be **off**. This one *is*
   Android's, and [PHONE-SETUP.md](PHONE-SETUP.md#developer-options-and-adb-over-wi-fi) says why
   it matters. It is on by default on a phone that has been used for development.

   ```bash
   make phone-settings   # fails, with the fix, unless stay_on_while_plugged_in is 0
   ```

   `make install-phone` and `make e2e` run it first. It was found on on 2026-11-26, as `7`,
   the value `scrcpy --stay-awake` sets (the cause is not confirmed), and the panel stayed lit
   and dimmed on the lock screen in front of a sleeping monitor (T4.16).

   An earlier version of this document recommended turning it **on**. That advice belonged to
   the abandoned design where the screen never slept and offline was faked with
   `screenBrightness = 0f`, and it is wrong now.

6. **Android's battery optimisation exemption** — Settings → Apps → desk-panel → Battery →
   **Unrestricted**, or from the host:

   ```bash
   adb shell dumpsys deviceidle whitelist +dev.bosco.deskpanel
   adb shell dumpsys deviceidle whitelist | grep -q dev.bosco.deskpanel
   ```

   **This is a different list from step 2 and it is the one T5.6's sparse offline alarm lives
   or dies on.** Without it, an `AlarmManager` allow-while-idle alarm requested for 15 minutes
   was deferred to **three days** on this device — measured 2026-09-19, and visible as
   `power_pending=+3d0h12m51s` on the alarm's `policyWhenElapsed` line while `requester` said
   `+12m51s`. The alarm is still *listed* as armed the whole time, so anything that checks only
   for its presence passes while recovery is three days away.

   The failure this produces is the project's worst shape: offline on battery, the panel goes
   dormant exactly as designed, and then nothing ever wakes it. Step 2 does not cover it — the
   vendor's *No restrictions* left the app absent from `deviceidle whitelist` on this phone.
   Check it the same way after every `adb install -r`, alongside the app-ops in step 4.

7. **Auto-rotate off**, phone in landscape. The app locks orientation itself, but this avoids
   fighting the system during setup.

Verify with a reboot: with a PC logged in, the panel should return to the foreground on its own
within about a minute of the first unlock, and the log should say `service started at boot`.
**With a PIN on the lock screen nothing runs until that unlock**: Android sends
`BOOT_COMPLETED` only then ([ADR 0025](adr/0025-the-app-starts-itself-at-boot.md)). Without a
PIN it is a minute or two after the boot, untouched. It needs
step 1 and "Display over other apps" from step 4. Without the second, the service starts but
cannot raise the panel, and the log shows `overlay=denied` next to `wake=retry`.

### These settings do not survive a reinstall

The two vendor permissions in step 4 are app-ops, and `adb install -r` resets them to denied.
That is worth knowing because nothing announces it: the panel keeps logging `screen=wake`
perfectly and simply stops turning the screen on. **Display over other apps goes too**: on
2026-10-19 an install reset `SYSTEM_ALERT_WINDOW` to `ignore`, and it had been off since wave 48's
install without anyone noticing. Without it, a panel covered by another app cannot come back
(T4.11), and the log says `overlay=denied` next to `wake=retry` every 30 s until it is
granted again (T4.12). The reset can land a
few seconds *after* `adb install` prints `Success`, so a set made straight away may be undone:
read it back once the app is running. After every install, `make install-phone` does it:
it sets the two vendor ops from the host and opens the Settings toggle for the third. By hand:

```bash
adb shell appops set dev.bosco.deskpanel 10020 allow   # Show on Lock screen
adb shell appops set dev.bosco.deskpanel 10008 allow   # background pop-up
adb shell appops get dev.bosco.deskpanel | grep MIUIOP
adb shell am start -a android.settings.action.MANAGE_OVERLAY_PERMISSION -d package:dev.bosco.deskpanel
adb shell appops get dev.bosco.deskpanel SYSTEM_ALERT_WINDOW | grep -q allow   # after the tap
```

### An adb grant does not last

MIUI's permission service, `com.lbe.security.miui`, keeps its own record of every app's
permissions and writes it back over Android's app-ops: every 30 minutes
(`AppOpsAdapter: start apply permission record!`) and on other triggers. An
`appops set … SYSTEM_ALERT_WINDOW allow` changes app-ops and not that record, so it reads back
`allow` and is undone later. Measured 2026-11-18: back at 10:57 (`overlay=back`), in use at 19:12,
and gone at 21:14:35 — `overlay=lost` was logged 0.6 s after the service's
`doApplyAppPermissionConfig`. Grant it in the Settings UI. The two vendor ops set from adb
read `allow` the next morning; whether they are safe from the same pass is not yet measured.

**The numeric ops are the vendor's own and Xiaomi documents none of them; they were read off
this device.** They are not stable across skins or versions, and on a stock Android build the
numbers mean something else entirely or nothing at all — which is why they are here and not in
the platform document. Setting them in the Settings UI is the durable route, and the one to use
on the phone that is actually going to live on the desk.

## Wireless debugging (development only)

The pairing flow itself is Android's and is in
[PHONE-SETUP.md](PHONE-SETUP.md#developer-options-and-adb-over-wi-fi). What belongs here is where
`adb` should run from:

**Run adb on the host, not inside the build container.** The container does ship `adb` — the
image installs `platform-tools` — but it should not be the thing that owns the phone, and the
reason is measured rather than assumed:

- The container reaches the host by `host.docker.internal`, which is **invented by Docker
  Desktop and absent on Docker Engine**, i.e. on Linux. `docker/compose.yml` now maps it with
  `extra_hosts: host.docker.internal:host-gateway`; without that line the name does not resolve
  at all and the only symptom is a Gradle task that cannot find a device.
- For the container to use the host's adb server, that server has to accept a connection from
  the bridge — and **adb cannot listen on one interface**. `adb -a -L tcp:172.17.0.1:5037
  nodaemon server` exits with `could not install *smartsocket* listener: listening on specified
  hostname currently unsupported`. The only thing that works is `adb -a`, which binds
  `0.0.0.0:5037` and hands **anyone on the LAN full adb control of the phone**, with no
  authentication in front of it. That is a large price for tidiness.

So: pair and connect from the host, and let the container build. On Windows that means
extracting `platform-tools` into `tools/platform-tools/` in this repo rather than installing
anything — a zip with no installer, `tools/` is gitignored, and deleting the folder removes it
completely, so the "nothing installed on Windows" promise ([ADR 0003](adr/0003-containerized-toolchain.md))
holds either way.

## Battery

Before leaving this running permanently, read [DEVICE-CARE.md](DEVICE-CARE.md). The short
version: disable ErP Ready in the BIOS so USB power drops with the PC, and let the phone cycle
instead of floating at 100% forever.
