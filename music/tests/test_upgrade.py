"""Simulate an existing home directory. No real services or user settings."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import receiver
import route
import upgrade

SOURCE=Path(__file__).resolve().parents[1]
SCREEN=Path(os.environ.get("ZERO_SCREEN",SOURCE/"screen.so")).resolve()


class Playback(unittest.TestCase):
    def test_partial_sample_is_not_a_drop(self):
        guard=receiver.VideoGuard()
        now=dict(playing=True,buffered=True,title="song")
        self.assertEqual(guard.check(now,1,None,True),"play")
        self.assertEqual(guard.check(now,1.3,dict(queue=150,empty=0),True),"play")
        self.assertEqual(guard.check(now,1.6,None,True),"play")
        self.assertEqual(guard.check(now,2.4,None,True),"stop")

    def test_no_change_to_working_native_output(self):
        hdmi=dict(index=2190,name="alsa_output.platform-3f902000.hdmi.hdmi-stereo",state="RUNNING")
        with patch.object(route,"listing",side_effect=[[hdmi,dict(index=5,name=route.VC4_NAME)],[]]), \
            patch.object(route,"pulse",return_value=hdmi["name"]) as pactl:
            self.assertEqual(route.Audio().apply(True,""),"HDMI")
            pactl.assert_called_once_with("get-default-sink")

    def test_recover_stereo_from_failed_pro_profile(self):
        card=dict(name="alsa_card.platform-3f902000.hdmi",active_profile="pro-audio",
                  profiles={"output:hdmi-stereo":dict(available=True)})
        self.assertEqual(route.hdmi_profile(card),"output:hdmi-stereo")
        card["profiles"]["output:hdmi-stereo"]["available"]=False
        self.assertIsNone(route.hdmi_profile(card))


@unittest.skipUnless(os.getuid()!=0 and SCREEN.exists(),"run user install checks after build")
class Upgrade(unittest.TestCase):
    def setUp(self):
        try:
            ctypes.CDLL("libmpv.so.2")
        except OSError:
            self.skipTest("libmpv2 required")
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        home=Path(td.name)
        self.app=home/".local/share/zero-music"
        self.cfg=home/".config/zero-music"
        self.run=home/"run/zero-music"
        self.cli=home/".local/bin/zero-music"
        video=home/".local/share/zero-music-video/bin"
        for folder in (self.app,self.run,self.cli.parent,self.cfg,video):
            folder.mkdir(parents=True)
        for src in SOURCE.glob("*.py"):
            if src.name!="upgrade.py":
                shutil.copyfile(src,self.app/src.name)
        self.old=self.app/"receiver.py"
        self.old.write_text(self.old.read_text()+"\n# previous version\n")
        self.old.chmod(0o755)
        self.cli.symlink_to(self.old)
        (self.cfg/"scene").write_text("nature")
        (self.cfg/"buffer-ms").write_text("240")
        (self.run/"output").write_text("hdmi")
        (self.run/"scene").write_text("nature")
        (self.app/"screen.so").write_text("old")
        (video/"python").symlink_to("/usr/bin/python3")
        (home/"yt_dlp.py").touch()
        self.calls=home/"calls"
        for name,action in (("mpv","exit 0"),("systemctl",'case "$*" in *is-active*) exit 0;; *) exit 88;; esac'),
            ("pactl",'case "$*" in get-default-sink) echo alsa_output.hdmi-stereo;; *list*) echo "[]";; *) exit 89;; esac'),
            ("sudo","exit 90")):
            cmd=self.cli.parent/name
            cmd.write_text('#!/bin/bash\necho "' + name + ' $@" >> "$HOME/calls"\n'+action+'\n')
            cmd.chmod(0o755)
        self.env=dict(os.environ,HOME=str(home),XDG_RUNTIME_DIR=str(home/"run"),
                PATH=str(self.cli.parent)+":"+os.environ["PATH"],PYTHONPATH=str(home))

    def command(self,*args,ok=True):
        proc=subprocess.run(args,cwd=SOURCE,env=self.env,stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,text=True,timeout=25)
        self.assertEqual(proc.returncode==0,ok,proc.stdout)
        return proc.stdout

    def player_systemctl(self,fail=False):
        cmd=self.cli.parent/"systemctl"
        cmd.write_text("""#!/bin/bash
echo "systemctl $@" >> "$HOME/calls"
case "$*" in
    "--user is-active --quiet zero-music.service"|"--user daemon-reload") exit 0 ;;
    "--user restart zero-music.service")
        if [[ "$FAIL" == 1 && -e "$HOME/.local/share/zero-music/upgrade.py" ]]; then exit 77; fi
        exit 0 ;;
    *) exit 88 ;;
esac
""")
        self.env["FAIL"]=str(int(fail))

    def test_player_installs_priority_and_rollback(self):
        self.player_systemctl()
        (self.cfg/"classic").touch()
        (self.cfg/"quality").write_text("fps")
        program=self.cfg.parent/"systemd/user/zero-music.service.d"/upgrade.PRIORITY
        self.command("bash","upgrade.sh","--player")
        self.assertIn("CPUWeight=400",program.read_text())
        self.assertIn("IOWeight=200",program.read_text())
        self.assertEqual((self.cfg/"quality").read_text(),"quality")
        self.assertEqual((self.run/"output").read_text(),"auto")
        self.assertTrue((self.cfg/"focus").is_file())
        self.assertFalse((self.cfg/"classic").exists())
        self.assertTrue((self.calls.parent/"Music").is_dir())
        for module in ("tags","pocket"):
            self.assertTrue((self.app/(module+".py")).is_file())
        self.assertIn("уже установлена",self.command("bash","upgrade.sh","--player"))
        self.assertEqual(self.calls.read_text().count("restart zero-music.service"),1)
        self.command(self.cli,"rollback")
        self.assertFalse(program.exists())
        self.assertEqual(self.calls.read_text().count("restart zero-music.service"),2)
        self.assertTrue((self.cfg/"classic").exists())
        self.assertFalse((self.cfg/"focus").exists())
        self.assertEqual((self.run/"output").read_text(),"hdmi")
        self.assertEqual((self.cfg/"quality").read_text(),"fps")
        self.assertIn("previous version",self.old.read_text())
        self.assertNotRegex(self.calls.read_text(),r"sudo|restart (pipewire|blue)|set-| stop |disable|volume|mute|paplay")

    def test_player_undo_failed_restart(self):
        self.player_systemctl(fail=True)
        self.command("bash","upgrade.sh","--player",ok=False)
        self.assertIn("previous version",self.old.read_text())
        self.assertFalse((self.cfg.parent/"systemd/user/zero-music.service.d"/upgrade.PRIORITY).exists())
        self.assertEqual(self.calls.read_text().count("restart zero-music.service"),2)
        self.assertEqual((self.run/"scene").read_text(),"nature")

    def test_upgrade_twice_and_revert(self):
        self.command("bash","upgrade.sh")
        self.assertEqual(self.old.read_bytes(),(SOURCE/"receiver.py").read_bytes())
        for name in ("zero-film","coast.png","dusk.png","playcheck.py"):
            self.assertTrue((self.app/name).is_file())
        self.assertEqual((self.cfg/"scene").read_text(),"video")
        for flag in upgrade.FLAGS:
            self.assertTrue((self.cfg/flag).exists())
        self.assertIn("уже установлена",self.command("bash","upgrade.sh"))
        self.command(self.cli,"rollback")
        self.assertIn("previous version",self.old.read_text())
        self.assertFalse((self.app/"zero-film").exists())
        self.assertEqual((self.app/"screen.so").read_text(),"old")
        self.assertEqual((self.cfg/"scene").read_text(),"nature")
        self.assertEqual((self.cfg/"buffer-ms").read_text(),"240")
        self.assertEqual((self.run/"output").read_text(),"hdmi")
        self.assertFalse((self.cfg/"native-film").exists())
        self.assertNotRegex(self.calls.read_text(),r"sudo|restart|set-| stop |disable|volume|mute|paplay")

    def test_preflight_leaves_running_install_alone(self):
        self.env["WAYLAND_SCANNER"]="/bin/false"
        self.command("bash","upgrade.sh",ok=False)
        self.assertFalse((self.run/"hidden").exists())
        self.assertEqual((self.run/"scene").read_text(),"nature")
        self.assertEqual((self.app/"screen.so").read_text(),"old")

    def test_automatic_revert_on_activation_error(self):
        cmd=self.cli.parent/"systemctl"
        cmd.write_text('#!/bin/bash\nif [[ -f "$HOME/.local/share/zero-music/upgrade.py" ]]; then exit 3; fi\n')
        output=self.command("bash","upgrade.sh",ok=False)
        self.assertIn("Возвращена копия",output)
        self.assertEqual((self.app/"screen.so").read_text(),"old")
        self.assertEqual((self.run/"scene").read_text(),"nature")
        self.assertIn("previous version",self.old.read_text())
        self.assertFalse((self.app/"zero-film").exists())
        self.assertFalse((self.run/"hidden").exists())
