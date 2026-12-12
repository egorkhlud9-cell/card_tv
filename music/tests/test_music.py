import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from gi.repository import GLib, Gio
import cairo
import blue
import route
import receiver
import view

MAC = "12_34_56_78_9A_BC"
DEV = "/org/bluez/hci0/dev_" + MAC
SPEAKER = dict(index=42, name="alsa_output.platform-sound.stereo-fallback",
               description="Built-in Audio Stereo", properties={"alsa.card_name": "ES8389"})
TV = dict(index=74, name="alsa_output.platform-3f902000.hdmi.hdmi-stereo")
TRANSFER = dict(index=231, sink=42, properties={"node.name": "bluez_input." + MAC + ".0"})


def tree():
    return {
        DEV: {blue.DEVICE: {"Connected": True, "Alias": "Galaxy", "UUIDs": [blue.SOURCE]},
              blue.CONTROL: {"Connected": True, "Player": DEV+"/player0"}},
        DEV+"/sep1/fd0": {blue.TRANSPORT: {"Device": DEV, "State": "active", "UUID": blue.SINK}},
        DEV+"/player0": {blue.PLAYER: {"Device": DEV, "Status": "playing", "Position": 1500,
            "Track": {"Title": "Проверка", "Artist": "Тест", "Duration": 182000}}}
    }


class PhoneTests(unittest.TestCase):
    def test_agent_registration_and_variants(self):
        node = Gio.DBusNodeInfo.new_for_xml(blue.AGENT_XML)
        self.assertEqual(node.interfaces[0].name, "org.bluez.Agent1")
        self.assertEqual(GLib.Variant("(os)", (blue.AGENT, "DisplayYesNo")).unpack()[0], blue.AGENT)

    def test_dbus_uses_system_interface(self):
        bus = Mock()
        bus.call_sync.return_value = GLib.Variant("(a{oa{sa{sv}}})", ({
            DEV: {blue.DEVICE: {"Connected": GLib.Variant("b", True)}}
        },))
        self.assertTrue(blue.objects(bus)[DEV][blue.DEVICE]["Connected"])
        blue.command(bus, DEV+"/player0", "Pause")
        self.assertEqual(bus.call_sync.call_args.args[2:4], (blue.PLAYER, "Pause"))
        blue.command(bus, DEV, "Next")
        self.assertEqual(bus.call_sync.call_args.args[2:4], (blue.CONTROL, "Next"))

    def test_paused_phone_starts_hdmi(self):
        t = tree()
        t[DEV+"/sep1/fd0"][blue.TRANSPORT]["State"] = "idle"
        t[DEV+"/player0"][blue.PLAYER]["Status"] = "paused"
        env = {"WAYLAND_DISPLAY": "wayland-1"}
        with tempfile.TemporaryDirectory() as tmp, patch.multiple(receiver,
                STATE=Path(tmp)/"now", HIDDEN=Path(tmp)/"hide", MODE=Path(tmp)/"mode",
                REOPEN=Path(tmp)/"show"), patch.object(receiver, "Display") as screen, \
                patch.object(receiver, "Audio") as audio, patch.object(blue, "system_bus"), \
                patch.object(blue, "objects", return_value=t), patch.object(receiver.signal, "signal"), \
                patch.object(receiver, "hdmi_connected", return_value=True), \
                patch.object(receiver, "displays", return_value=[(env, {"HDMI-A-1": True})]), \
                patch.object(receiver.time, "sleep", side_effect=KeyboardInterrupt):
            audio.return_value.output = "Cardputer"
            with self.assertRaises(KeyboardInterrupt):
                receiver.serve()
            audio.return_value.apply.assert_called_once_with(True, MAC)
            screen.return_value.sync.assert_called_once_with(env, True, False)

    def test_track(self):
        now = blue.current(tree())
        self.assertEqual(now["title"], "Проверка")
        self.assertTrue(now["active"] and now["playing"])
        self.assertEqual(now["duration"], 182000)
        self.assertEqual(now["control"], DEV+"/player0")

    def test_no_metadata(self):
        t = tree()
        t.pop(DEV+"/player0")
        now = blue.current(t)
        self.assertTrue(now["playing"])
        self.assertIsNone(now["position"])
        self.assertEqual(now["title"], "")

    def test_headset_and_disconnected_ignored(self):
        t = tree()
        t[DEV][blue.DEVICE]["UUIDs"] = [blue.SINK]
        t[DEV+"/sep1/fd0"][blue.TRANSPORT]["UUID"] = blue.SOURCE
        self.assertIsNone(blue.current(t))
        t = tree()
        t[DEV][blue.DEVICE]["Connected"] = False
        self.assertIsNone(blue.current(t))

    def test_paused_seek_resume(self):
        now = receiver.stamp(blue.current(tree()), None, 1)
        pause = receiver.stamp(dict(now, playing=False), now, 3)
        self.assertEqual(pause["anchor"], 3500)
        resumed = receiver.stamp(dict(pause, playing=True), pause, 15)
        self.assertEqual(resumed["anchor"], 3500)
        self.assertEqual(resumed["since"], 15)
        seek = receiver.stamp(dict(resumed, position=80000), resumed, 16)
        self.assertEqual(seek["anchor"], 80000)
        self.assertIsNone(blue.ms(0xffffffff))

    def test_pairing_only_trusts_confirmed_phone(self):
        adapter = "/org/bluez/hci0"
        t = {adapter: {blue.ADAPTER: {"Alias": "Cardputer", "Powered": True,
             "Discoverable": False, "Pairable": False, "PairableTimeout": 0,
             "DiscoverableTimeout": 180, "UUIDs": [blue.SINK]}}, DEV: {
             blue.DEVICE: {"Paired": False, "Trusted": False, "Alias": "Phone"}}}
        bus, loop, invocation = Mock(), Mock(), Mock()
        timeout = Mock()
        def fake_loop():
            fn = bus.register_object.call_args.args[2]
            args = GLib.Variant("(ou)", (DEV, 1234))
            fn(bus, ":1.43", blue.AGENT, "", "RequestConfirmation", args, invocation)
            invocation.return_dbus_error.assert_called_once()
            fn(bus, ":1.42", blue.AGENT, "", "RequestConfirmation", args, invocation)
            invocation.return_value.assert_called_once()
            t[DEV][blue.DEVICE]["Paired"] = True
            timeout.call_args.args[1]()
        loop.run.side_effect = fake_loop
        with patch.object(blue, "objects", return_value=t), patch.object(blue, "call", return_value=(":1.42",)) as call, \
             patch.object(blue.sys, "stdin") as tty, patch.object(blue.select, "select", return_value=([1], [], [])), \
             patch.object(GLib, "unix_signal_add"), patch.object(GLib, "timeout_add", timeout), \
             patch.object(GLib, "MainLoop", return_value=loop), patch("builtins.print"):
            tty.readline.return_value = "yes\n"
            blue.pair(bus)
        writes = [c.args[4].unpack() for c in call.call_args_list if c.args[3] == "Set"]
        self.assertIn((blue.DEVICE, "Trusted", True), writes)
        self.assertIn((blue.ADAPTER, "Discoverable", False), writes)
        self.assertIn((blue.ADAPTER, "Pairable", False), writes)
        bus.unregister_object.assert_called_once()


class RouteTests(unittest.TestCase):
    def test_drm_hotplug(self):
        with tempfile.TemporaryDirectory() as root:
            tmp = Path(root)
            state = tmp/"card0-HDMI-A-1"/"status"
            state.parent.mkdir()
            state.write_text("connected\n")
            self.assertTrue(route.hdmi_connected(tmp))
            state.write_text("disconnected\n")
            self.assertFalse(route.hdmi_connected(tmp))

    def test_two_compositors(self):
        lcd = ({"WAYLAND_DISPLAY": "wayland-0"}, route.outputs('SPI-1 "LCD"\n  Enabled: yes'))
        hdmi = ({"WAYLAND_DISPLAY": "wayland-1"}, route.outputs('HDMI-A-1 "TV"\n  Enabled: yes'))
        self.assertEqual(route.pick_display([lcd, hdmi], True), hdmi[0])
        self.assertEqual(route.pick_display([hdmi, lcd], False), lcd[0])
        self.assertTrue(receiver.television("auto", True, [lcd, hdmi]))
        hdmi[1]["HDMI-A-1"] = False
        self.assertFalse(receiver.television("auto", True, [lcd, hdmi]))
        self.assertFalse(receiver.television("local", True, []))
        self.assertTrue(receiver.television("hdmi", False, []))

    def test_output_ranking(self):
        usb = dict(index=80, name="alsa_output.usb-mic", priority=9999)
        bt = dict(index=67, name="bluez_output.headphones")
        sinks = [TV, usb, bt, SPEAKER]
        self.assertEqual(route.choose_sink(sinks, True), TV)
        self.assertEqual(route.choose_sink(sinks, False), SPEAKER)
        unplugged = dict(TV, active_port="hdmi-1", ports=[dict(name="hdmi-1", availability="no")])
        self.assertIsNone(route.choose_sink([unplugged], True))
        self.assertIsNone(route.choose_sink([bt], False))

    def test_vc4_pro_audio_only(self):
        card = dict(name="alsa_card.platform-3f902000.hdmi", active_profile="off",
                    profiles={"off": {"available": True}, "pro-audio": {"available": True}})
        sink = dict(index=63, name="alsa_output.platform-3f902000.hdmi.pro-output-0")
        with patch.object(route, "listing", side_effect=[[SPEAKER], [card], [SPEAKER, sink], [TRANSFER]]), \
                patch.object(route, "pulse", return_value=SPEAKER["name"]) as pulse, \
                patch.object(route.time, "sleep"):
            self.assertEqual(route.Audio().apply(True, MAC), "HDMI")
            pulse.assert_any_call("set-card-profile", card["name"], "pro-audio")
            pulse.assert_any_call("set-default-sink", sink["name"])
            pulse.assert_any_call("move-sink-input", "231", sink["name"])
        card["profiles"]["pro-audio"]["available"] = False
        self.assertIsNone(route.hdmi_profile(card))

    def test_direct_hdmi(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(route, "RUNTIME", Path(tmp.name)))
        sink = dict(index=101, name=route.VC4_NAME)
        card = dict(name="alsa_card.platform-3f902000.hdmi", active_profile="pro-audio")
        with patch.object(route, "listing", side_effect=[[SPEAKER], [card], [SPEAKER],
                          [SPEAKER, sink], [TRANSFER]]), patch.object(route, "run") as run, \
                patch.object(route, "pulse", return_value=SPEAKER["name"]) as pulse, \
                patch.object(route, "hdmi_connected", return_value=True), \
                patch.object(Path, "exists", return_value=True), patch.object(route.time, "sleep"):
            self.assertEqual(route.Audio().apply(True, MAC), "HDMI")
            self.assertIn("hdmi:CARD=vc4hdmi,DEV=0", run.call_args.args[-1])
            pulse.assert_any_call("move-sink-input", "231", route.VC4_NAME)

    def test_profile(self):
        card = {"name": "alsa_card.vc4hdmi", "active_profile": "off", "profiles": {
            "off": {}, "output:hdmi-stereo": {"available": "yes"}}}
        self.assertEqual(route.hdmi_profile(card), "output:hdmi-stereo")
        self.assertIsNone(route.hdmi_profile(dict(card, active_profile="HiFi")))

    def test_phone_only(self):
        self.assertTrue(route.phone_stream(TRANSFER, MAC))
        self.assertFalse(route.phone_stream(TRANSFER, "DE_AD_BE_EF_00_01"))
        self.assertFalse(route.phone_stream(dict(properties={"node.name":"Firefox"}), MAC))

    def test_late_hdmi_and_restore(self):
        sinks = [SPEAKER]
        default = ["alsa_output.usb"]
        calls = []
        streams = [dict(TRANSFER), {"index": 233, "sink": 42, "properties": {"node.name":"Firefox"}}]
        def server(*args):
            calls.append(args)
            if args[0] == "-f":
                return json.dumps({"sinks": sinks, "cards": [], "sink-inputs": streams}[args[-1]])
            if args[0] == "get-default-sink":
                return default[0]
            if args[0] == "set-default-sink":
                default[0] = args[1]
        with patch.object(route, "pulse", side_effect=server):
            audio = route.Audio()
            self.assertEqual(audio.apply(True, MAC), "Cardputer")
            sinks.append(TV)
            self.assertEqual(audio.apply(True, MAC), "HDMI")
            self.assertIn(("move-sink-input", "231", TV["name"]), calls)
            self.assertNotIn(("move-sink-input", "233", TV["name"]), calls)
            streams[0]["sink"] = 74
            sinks.remove(TV)
            self.assertEqual(audio.apply(False, MAC), "Cardputer")
            self.assertIn(("move-sink-input", "231", SPEAKER["name"]), calls)
            sinks.append(dict(name="alsa_output.usb", index=62))
            audio.release()
            self.assertEqual(default[0], "alsa_output.usb")


class ScreenTests(unittest.TestCase):
    def test_real_render_and_interaction(self):
        now = receiver.stamp(blue.current(tree()), None, 100)
        now.update(output="HDMI", title="Очень длинное название " * 7, artist="Ы"*150)
        for w, h in ((320, 170), (1280, 720), (1920, 1080)):
            scene = view.Scene(now, w, h)
            canvas = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
            scene.paint(cairo.Context(canvas), now, 105)
            self.assertNotEqual(bytes(canvas.get_data()[:3]), b"\0\0\0")
            for x, action in ((-108, "Previous"), (0, "Pause"), (108, "Next")):
                cx, cy, k = scene.controls
                self.assertEqual(scene.hit(scene.dx+(cx+x*k)*scene.scale, scene.dy+cy*scene.scale, True), action)
        self.assertEqual(view.elapsed(63000), "1:03")


if __name__ == "__main__":
    unittest.main()
