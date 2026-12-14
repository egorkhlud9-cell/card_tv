# ZERO Music Studio — Cardputer Zero Lite

**Experimental hardware release.** Built on the existing ZERO Music 2 Bluetooth / cinema receiver; no Chromium and no second audio decoder for the controller.

## Upgrade an installed ZERO Music 2

Run as the desktop user (not sudo). Existing Bluetooth pairing, buffering engine and preferences are retained.

```bash
git clone -b zero-music-studio https://github.com/egorkhlud9-cell/card_tv.git ~/zero-music-studio-src
bash ~/zero-music-studio-src/music/studio-install.sh
```

Open **ZERO Music Studio** from APPLaunch (if its applications directory exists) or the desktop applications menu. The installer uses sudo only for dependencies and the optional APPLaunch registration. For a clean stock installation, first use the original `music/install.sh --no-pair` on this branch, then the Studio installer.

Update: `git -C ~/zero-music-studio-src pull --ff-only` and rerun the installer. To roll back the latest installation:

```bash
bash ~/zero-music-studio-src/music/studio-install.sh --rollback
```

## Operating modes

- Internal LCD only: artwork, title/artist, progress, controls, search and saved tracks.
- HDMI + internal LCD: existing cinema/artwork on HDMI and a separate control deck on LCD (if both outputs are enabled in Wayland). HDMI scenes: Artwork, Video, Ambient.
- Audio is independent of the screen. Auto selects HDMI only with a connected monitor and valid ALSA ELD or CTA EDID audio capabilities. Cardputer mode uses its local sink. HDMI mode requests HDMI but falls back to local if audio is unavailable. Headphone detection takes priority in all three modes. If the driver exposes neither a jack switch nor a positive Pulse port indication, use Cardputer manually.
- Bluetooth receiver remains available. The app can pause the phone before starting its own track, and a resumed phone takes over from the app. No private accounts or credentials.
- Search YouTube or SoundCloud public tracks (yt-dlp); local Music / Музыка files; Saved favorites. Select a result with Enter. Search results form a sequential queue. Stream support depends on providers and yt-dlp. Clips remain the existing muted, matched-video path; not guaranteed for every song.

## Controls

Tab / Shift+Tab / Enter navigate all buttons. F1 Now, F2 Search, F3 Mix. In the search entry press Enter to search, Down to focus the first result and Enter to play. In Now, Left/Right seek on app tracks; N/P next/previous. +/- changes output volume; Esc closes LCD without stopping music. To switch back to phone, use BT in Search.

Mix: Auto / Cardputer / HDMI audio, volume, HDMI scene, previous/play/next. The HDMI display is not switched off when selecting Cardputer audio.

Existing CLI: `zero-music show`, `zero-music doctor`, `zero-music local|auto|hdmi`, `zero-music play|pause|next|previous`.
`zero-music local` now changes audio only when Studio is enabled.

## Diagnostics

```bash
journalctl --user -u zero-music.service -n 100 --no-pager
~/.local/bin/zero-music doctor
~/.local/bin/zero-music memory
cat /proc/asound/card*/eld* 2>/dev/null
wlr-randr
pactl list short sinks
```

Hardware acceptance: start with no HDMI, search and play a track, plug an HDMI monitor with audio, verify LCD remains on the deck; select Cardputer; insert headphones and verify local audio even with HDMI; remove headphones; unplug HDMI; verify Bluetooth and local file playback. Confirm no excessive swap using `free -h` and the existing memory command. Both displays and ES8389 behavior require a real Cardputer; no measured latency or RAM reduction is claimed.

Automated tests: `PYTHONPATH=music python3 -m unittest discover -s music/tests -p test_studio.py`.

## APPLaunch loading fix

The APPLaunch child now draws the first LCD frame itself; the audio supervisor starts asynchronously. The launcher-provided framebuffer and keyboard paths take precedence. A visible inherited Wayland session is supported too. The foreground lock suppresses duplicate LCD windows from the audio supervisor. On stock framebuffer use Tab to change pages, arrows to select, Enter to activate; Space toggles playback on Now, Esc returns or closes. Diagnostics: `tail -n 80 ~/.local/state/zero-music/studio-launch.log` and `cat /proc/fb`. Hardware qualification is still required.

## Audio-first performance patch

LCD media progress is redrawn once per second; cached artwork is used during playback, with cover discovery deferred until paused. LCD processes run at lower CPU priority, volume and fallback jack polling are throttled. Network audio starts with a 3 s cache target; Studio Bluetooth Smooth uses an 800 ms initial PCM buffer (adds latency). Existing explicit buffer preferences are preserved until you run `zero-music smooth`. Reconnect Bluetooth or restart the receiver to apply the new buffer. `zero-music standard` returns to 240 ms. No global process freezing or network changes. Test on hardware with the same track and output before/after.

## Studio 3 compact experience

One shared Cairo UI runs on native framebuffer and GTK. F/X/Z/C work as Up/Down/Left/Right without Fn outside text entry; actual arrow codes work as well. S/D and F/X adjust volume on Now; Space toggles playback; Z/C changes tracks; Enter opens a six-item circular menu; Esc goes back or closes. In search all letters, including F/X/Z/C/S/D, type normally; use Tab for sources and Enter for results. The actual Fn+S/D system volume shortcut remains supported. Album-derived colors are computed from a tiny sampled image only when art changes. HDMI keeps the existing full-screen artwork/video/landscape renderer; the LCD is a separate full player/deck. Scene selection uses illustrated previews. Queue selection, favorites and audio route remain available from the menu. Native PipeWire mode is preserved by the installer.

## Optional permanent radio fix (stock CM0)

The confirmed on-device runtime fix comes from https://github.com/CardputerZero/launcher/issues/295. With Wi-Fi connected, run `sudo bash music/radio-install.sh` to apply the three coexistence settings and install a root-owned NetworkManager dispatcher. It only acts on wlan0 up events on a detected CM0/brcmfmac device. It does not edit firmware files, restart Wi-Fi or touch the Bluetooth audio engine. The dispatcher is separate from application installation and rollback. Remove using `sudo bash music/radio-install.sh --remove`; runtime settings remain until the next driver reload or reboot. Tested packet layout and device/event guard in CI; reboot behavior must be checked on the actual device.
