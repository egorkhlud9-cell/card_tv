# TV-mode suspension and memory policy

This document defines the intended behaviour. It is not permission to freeze
services until the transition manager and recovery path have passed tests.

## Goal

TV mode is a mode switch, not a smaller interface. Preserve the full premium
launcher and media experience while suspending unrelated background work so
that CPU time, memory pressure and I/O are not wasted.

## Use the freezer, not process killing

Use systemd's service-level `freeze` and `thaw` operations. The kernel has
cgroup v2 freezer support and systemd 257 exposes these commands. Do not send
SIGSTOP to arbitrary PIDs, freeze the whole user slice, or freeze the root
cgroup. Service cgroups give us a named, auditable and reversible boundary.

Freezing does not necessarily release a process's RAM. It stops its tasks from
running. The benefit is lower CPU/background activity and avoiding work while
the TV session is active; memory remains allocated until the service is
stopped or exits. Therefore the design combines freezing with *optional*
stopping only for services proven safe to restart. Never promise that freezing
alone will reclaim RAM.

## Always keep responsive

Never freeze or stop:
- `ssh.service` or the current SSH session;
- `NetworkManager.service`, `wpa_supplicant.service`, or network routes;
- `dbus.service`, `systemd-logind.service`, `systemd-udevd.service`;
- `user@1000.service` or the user systemd manager;
- the active compositor / display server;
- the HDMI hot-plug watcher and TV session supervisor;
- the TV UI, media player while playing, audio session manager while audio is
  active, or the phone-remote endpoint while it is in use;
- any service whose dependency tree includes one of the above.

The internal-screen confirmation bridge must remain alive until the user has
accepted or declined. Do not freeze APPLaunch before this prompt has completed.

## Candidate optional services

These are candidates for measured, reversible suspension, not a blanket list:
- desktop file manager and desktop icons (`pcmanfm`);
- desktop panel (`wf-panel-pi`);
- unused GVFS volume monitors and GVFS helpers;
- unused desktop portals, only if no active TV component requires them;
- PackageKit only when no package transaction is running;
- Avahi only if ZERO TV does not rely on mDNS discovery;
- RaspyJack web/device services only when the user has explicitly chosen TV
  mode and confirmed those tools are not in use;
- ZeroClaw only if the user opts to pause it for TV mode.

Some candidates are children of a session scope rather than independent
systemd services. Do not freeze their parent session scope: that could freeze
labwc, the compositor, the confirmation bridge, or the TV UI. First give each
candidate an explicit, separately managed lifecycle or leave it running.

## Entry transaction

1. Detect HDMI hot-plug; show a prompt on the internal display. Do not switch
   modes automatically.
2. On decline, leave the current session untouched.
3. On accept, verify SSH/network health, storage health, no package transaction,
   available memory, CMA state and that the TV renderer can start.
4. Save a transaction record containing boot ID, timestamp, active units and
   the exact list of units ZERO TV successfully froze/stopped.
5. Start and verify the HDMI UI and media/remote services.
6. Freeze only the approved optional units, one at a time, checking each result.
7. If any step fails, thaw every unit frozen by this transaction, restore
   services stopped by this transaction, stop the partial TV session and return
   to the internal display with an error message.

Do not use a fixed list of services as proof they were active. Capture each
unit's original state and only modify active units.

## Exit transaction

1. Keep SSH, Wi-Fi and the supervisor alive.
2. Stop media playback cleanly and close TV UI resources.
3. Thaw only units recorded as frozen by the current transaction.
4. Restart only units recorded as stopped by the current transaction.
5. Verify internal display / APPLaunch recovery.
6. Delete the transaction record only after successful restoration.

If the supervisor crashes or the device reboots, a boot-time recovery unit
must inspect the transaction record and restore the saved state. Recovery must
be idempotent and must never freeze infrastructure.

## Memory and performance measurements

Capture before/after snapshots with:
- `MemAvailable`, `Cached`, `Slab`, `SReclaimable`, `SUnreclaim`;
- `/proc/pressure/memory` and `/proc/pressure/cpu`;
- zram and swap usage / I/O;
- per-process PSS from `/proc/<pid>/smaps_rollup` where permitted;
- CMA total/free and GPU memory;
- player dropped frames, decode path, CPU load and temperature.

Do not run `drop_caches` as routine optimisation. Do not disable swap without
a measured reason. A swap file is emergency capacity, not a substitute for
RAM. Treat sustained zram churn, rising unreclaimable slab, low CMA headroom,
or frequent OOM events as a failed performance test.

## Acceptance criteria

- Declining the HDMI prompt changes nothing.
- Entering TV mode never breaks SSH or Wi-Fi.
- The TV UI and audio continue while optional services are frozen.
- Every frozen/stopped service is restored on exit.
- Forced supervisor termination and reboot both recover to a usable normal
  session.
- No service outside the transaction's explicit allow-list is modified.
