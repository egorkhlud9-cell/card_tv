"""BlueZ receiver metadata, AVRCP commands and a short-lived SSH pairing agent."""

import select
import signal
import sys
import time
from gi.repository import Gio, GLib

ADAPTER = "org.bluez.Adapter1"
DEVICE = "org.bluez.Device1"
PLAYER = "org.bluez.MediaPlayer1"
CONTROL = "org.bluez.MediaControl1"
TRANSPORT = "org.bluez.MediaTransport1"
AGENT_MANAGER = "org.bluez.AgentManager1"
AGENT = "/org/zeromusic/agent"
SOURCE = "0000110a"
SINK = "0000110b"
PROPS = "org.freedesktop.DBus.Properties"
V = GLib.Variant


def call(bus, path, interface, method, params=None, target="org.bluez"):
    return bus.call_sync(target, path, interface, method, params, None,
                         Gio.DBusCallFlags.NONE, 3000, None).unpack()


def system_bus():
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def objects(bus):
    return call(bus, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")[0]


def has_uuid(properties, prefix):
    return any(s.lower().startswith(prefix) for s in properties.get("UUIDs", []))


def clean(value, size=180):
    return " ".join("".join(c if c.isprintable() else " " for c in str(value or "")).split())[:size]


def ms(value):
    return value if isinstance(value, int) and 0 <= value < 0xffffffff else None


def current(tree):
    """Match a remote player only to its own receiving transport, never to a headset."""
    choices = []
    for path, obj in tree.items():
        d = obj.get(DEVICE, {})
        if not d.get("Connected"):
            continue
        profiles = obj.get(CONTROL, {})
        players = []
        transports = []
        for child, entry in tree.items():
            for kind in (PLAYER, TRANSPORT):
                data = entry.get(kind)
                if data is None or data.get("Device", child.split("/player")[0].split("/fd")[0]) != path:
                    continue
                if kind == PLAYER:
                    players.append((child, data))
                else:
                    uuid = data.get("UUID", "").lower()
                    if uuid.startswith(SINK) or (uuid.startswith(SOURCE) and has_uuid(d, SOURCE)
                                                 and not has_uuid(d, SINK)):
                        transports.append(data)
        if not transports and not (players and has_uuid(d, SOURCE)):
            continue
        active = any(t.get("State") in ("pending", "active") for t in transports)
        pl, p = max(players, default=("", {}), key=lambda x: (
            x[0] == profiles.get("Player"), x[1].get("Status") == "playing", bool(x[1].get("Track"))))
        track = p.get("Track") or {}
        status = p.get("Status")
        playing = status in ("playing", "forward-seek", "reverse-seek") or (
            active and status not in ("stopped", "paused", "error"))
        choices.append(dict(device=path, phone=clean(d.get("Alias") or d.get("Name") or "Bluetooth", 64),
                            control=pl or (path if profiles.get("Connected") else ""),
                            active=active, playing=playing, title=clean(track.get("Title")),
                            artist=clean(track.get("Artist")), album=clean(track.get("Album")),
                            duration=ms(track.get("Duration")) or 0, position=ms(p.get("Position"))))
    return max(choices, default=None, key=lambda x: (x["active"], x["playing"], bool(x["title"])))


def command(bus, path, action):
    if not path or action not in {"Play", "Pause", "Next", "Previous"}:
        return
    call(bus, path, PLAYER if "/player" in path else CONTROL, action)


AGENT_XML = """<node><interface name="org.bluez.Agent1">
<method name="Release"/><method name="Cancel"/>
<method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
<method name="RequestAuthorization"><arg type="o" direction="in"/></method>
<method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
<method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
<method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
</interface></node>"""


def pair(bus):
    if not sys.stdin.isatty():
        raise RuntimeError("Открой обычное SSH-окно с терминалом и запусти ~/.local/bin/zero-music pair")
    tree = objects(bus)
    adapters = [(k, v[ADAPTER]) for k, v in tree.items() if ADAPTER in v]
    if not adapters:
        raise RuntimeError("Нет Bluetooth-адаптера. Проверь rfkill list bluetooth и bluetoothctl show.")
    adapter, old = max(adapters, key=lambda x: (has_uuid(x[1], SINK), x[1].get("Powered", False)))
    owner = call(bus, "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner",
                 V("(s)", ("org.bluez",)), "org.freedesktop.DBus")[0]
    loop = GLib.MainLoop()
    selected = None
    deadline = time.monotonic() + 150
    restored = []
    result = False

    def write(path, interface, key, kind, value):
        call(bus, path, PROPS, "Set", V("(ssv)", (interface, key, V(kind, value))))

    def ask(path, pin=None):
        d = objects(bus).get(path, {}).get(DEVICE, {})
        print("\nУстройство", clean(d.get("Alias")), clean(d.get("Address")))
        if pin is not None:
            print(f"Код {pin:06d}. Сверь его с экраном телефона.")
        print("Подтвердить сопряжение? [yes/нет] ", end="", flush=True)
        ready, _, _ = select.select([sys.stdin], [], [], max(0, min(25, deadline-time.monotonic())))
        return bool(ready) and sys.stdin.readline().strip().casefold() in ("yes", "y", "да", "д")

    def handler(conn, sender, path, interface, method, params, invocation):
        nonlocal selected
        args = params.unpack()
        valid = sender == owner and time.monotonic() < deadline
        ok = False
        try:
            if valid and method in ("Release", "Cancel"):
                if method == "Release":
                    loop.quit()
                else:
                    selected = None
                ok = True
            elif valid and args and args[0].startswith(adapter + "/dev_") and selected in (None, args[0]):
                if method in ("RequestConfirmation", "RequestAuthorization"):
                    ok = ask(*args)
                    if ok:
                        selected = args[0]
                elif method == "AuthorizeService":
                    audio = args[1].lower().startswith((SOURCE, SINK, "0000110c", "0000110e", "0000110f"))
                    ok = audio and (args[0] == selected or ask(args[0]))
                    if ok:
                        selected = args[0]
        except (GLib.Error, OSError) as exc:
            print(exc, file=sys.stderr)
        if ok:
            invocation.return_value(V("()", ()))
        else:
            invocation.return_dbus_error("org.bluez.Error.Rejected", "Pairing not confirmed")

    def check():
        nonlocal result
        if time.monotonic() >= deadline:
            loop.quit()
            return False
        try:
            for path, item in objects(bus).items():
                dev = item.get(DEVICE, {})
                if not path.startswith(adapter + "/dev_"):
                    continue
                if path == selected and dev.get("Paired"):
                    if not dev.get("Trusted"):
                        write(path, DEVICE, "Trusted", "b", True)
                elif not (dev.get("Paired") and dev.get("Trusted") and dev.get("Connected")
                          and has_uuid(dev, SOURCE) and not selected):
                    continue
                print("Готово. Выбери на телефоне вывод мультимедиа через Bluetooth и запусти музыку.")
                result = True
                loop.quit()
                return False
        except GLib.Error as exc:
            print(exc, file=sys.stderr)
            loop.quit()
            return False
        return True

    info = Gio.DBusNodeInfo.new_for_xml(AGENT_XML)
    reg = bus.register_object(AGENT, info.interfaces[0], handler, None, None)
    registered = False
    try:
        if not old.get("Powered"):
            write(adapter, ADAPTER, "Powered", "b", True)
        call(bus, "/org/bluez", AGENT_MANAGER, "RegisterAgent", V("(os)", (AGENT, "DisplayYesNo")))
        registered = True
        call(bus, "/org/bluez", AGENT_MANAGER, "RequestDefaultAgent", V("(o)", (AGENT,)))
        for key in ("Pairable", "Discoverable"):
            if not old.get(key):
                for name, kind, val in [(key+"Timeout", "u", 150), (key, "b", True)]:
                    if name in old:
                        write(adapter, ADAPTER, name, kind, val)
                        restored.append((name, kind, old[name]))
        alias = clean(old.get("Alias") or old.get("Name"))
        print(f"\nОткрой Bluetooth на телефоне и выбери «{alias}». Окно сопряжения — 150 секунд.")
        print("Если уже подключён, включи музыку. Ctrl+C закрывает только сопряжение.")
        GLib.timeout_add(800, check)
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, loop.quit)
        loop.run()
    finally:
        for name, kind, val in reversed(restored):
            try:
                write(adapter, ADAPTER, name, kind, val)
            except GLib.Error as exc:
                print(exc, file=sys.stderr)
        if registered:
            try:
                call(bus, "/org/bluez", AGENT_MANAGER, "UnregisterAgent", V("(o)", (AGENT,)))
            except GLib.Error:
                pass
        bus.unregister_object(reg)
    if not result:
        print("Повторить подключение можно командой ~/.local/bin/zero-music pair")
