#!/usr/bin/python3
"""GTK3 Wayland player, with a cached Cairo scene and small redraw regions."""

import hashlib
import json
import math
from pathlib import Path
import random
import sys
import time
import cairo

WHITE = "F8F9FF"
SOFT = "C3C5D3"
MUTED = "9194AB"
THEMES = [
    ("151641", "6847A4", "F66A91", "FFBE80", "FF9CAD"),
    ("092437", "176589", "3CC9B8", "FCDE8D", "75E9D1"),
    ("121C4A", "3349BC", "A26DEE", "FFBBC9", "B7ADFF"),
    ("281431", "973F6E", "FF804D", "FFDA79", "FFB383"),
    ("101E45", "2960A9", "6FBDE8", "FFDAA5", "92D5FF"),
]


def rgb(color):
    return tuple(int(color[i:i+2], 16)/255 for i in (0, 2, 4))


def ink(c, color, a=1):
    c.set_source_rgba(*rgb(color), a)


def rect(c, x, y, w, h):
    c.rectangle(x, y, w, h)
    c.fill()


def disc(c, x, y, r):
    c.arc(x, y, r, 0, math.tau)
    c.fill()


def rounded(c, x, y, w, h, radius):
    c.new_sub_path()
    for i, (cx, cy) in enumerate(((x+w-radius, y+radius), (x+w-radius, y+h-radius),
                                  (x+radius, y+h-radius), (x+radius, y+radius))):
        c.arc(cx, cy, radius, (i-1)*math.pi/2, i*math.pi/2)
    c.close_path()


def line(c, points, width=2):
    c.set_line_width(width)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.move_to(*points[0])
    for point in points[1:]:
        c.line_to(*point)
    c.stroke()


def gradient(c, y, end, stops):
    g = cairo.LinearGradient(0, y, 0, end)
    for pos, color in stops:
        g.add_color_stop_rgb(pos, *rgb(color))
    c.set_source(g)


def glow(c, x, y, r, color, alpha):
    g = cairo.RadialGradient(x, y, 0, x, y, r)
    for pos, scale in ((0, 1), (.5, .47), (1, 0)):
        g.add_color_stop_rgba(pos, *rgb(color), alpha*scale)
    c.set_source(g)
    rect(c, x-r, y-r, 2*r, 2*r)


def label(c, value, x, y, size, color=WHITE, width=None, bold=False, align="left", minimum=None):
    value = str(value).strip()
    c.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL,
                       cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    c.set_font_size(size)
    if width:
        actual = c.text_extents(value).x_advance
        if actual > width and minimum:
            size = max(minimum, size * width / actual)
            c.set_font_size(size)
        if c.text_extents(value).x_advance > width:
            lo, hi = 0, len(value)
            while lo < hi:
                mid = (lo + hi + 1)//2
                if c.text_extents(value[:mid]+"…").x_advance <= width:
                    lo = mid
                else:
                    hi = mid-1
            value = value[:lo].rstrip()+"…"
    length = c.text_extents(value).x_advance
    ink(c, color)
    c.move_to(x - (length if align == "right" else length*.5 if align == "center" else 0), y)
    c.show_text(value)
    return length


def artwork(c, x, y, size, palette, seed):
    """An offline, track-specific illustration. Nothing is fetched from the phone or the web."""
    night, mid, light, gold, _ = palette
    rng = random.Random(seed)
    c.save()
    c.translate(x, y)
    c.scale(size/500, size/500)
    rounded(c, 0, 0, 500, 500, 23)
    c.clip()
    gradient(c, 0, 368, [(0, night), (.36, mid), (.73, light), (1, gold)])
    c.paint()
    sun = rng.randint(183, 316)
    glow(c, sun, 256, 263, light, .65)
    glow(c, sun, 239, 156, gold, .5)
    for _ in range(188):
        sx, sy = rng.randrange(500), rng.randrange(252)
        ink(c, WHITE, rng.uniform(.22, .89)*(1-sy/315))
        disc(c, sx, sy, rng.uniform(.38, 1.28))
    ink(c, WHITE, .65)
    line(c, [(sun-108, 88), (sun-43, 62)], .9)
    disc(c, sun-108, 88, 1.7)
    for r in (116, 121, 171):
        ink(c, WHITE, .18 if r != 121 else .07)
        c.arc(sun, 234, r, 0, math.tau)
        c.set_line_width(.9)
        c.stroke()
    c.save()
    c.arc(sun, 234, 93, 0, math.tau)
    c.clip()
    gradient(c, 141, 325, [(0, "FFF7D6"), (.57, gold), (1, light)])
    rect(c, 0, 140, 500, 97)
    for n in range(12):
        rect(c, 0, 238+n*8, 500, 7.6-n*.47)
    c.restore()
    # Jagged ridges with a valley opening towards the sun.
    for layer in range(5):
        phase = rng.random()*8
        c.move_to(-3, 399)
        edge = 0
        for px in range(-3, 505, 2):
            edge = edge*.82 + rng.uniform(-3.1, 3.1)
            dist = abs(px-sun)/250
            h = 292+layer*18 - dist*(77+layer*2)
            h += (math.cos(px/32+phase)*15 + math.sin(px/12+phase)*5)*(.35+dist)+edge
            c.line_to(px, h)
        c.line_to(505, 399)
        c.close_path()
        ink(c, (mid, mid, night, night, "0D1026")[layer], (.45, .68, .58, .81, .93)[layer])
        c.fill()
    gradient(c, 363, 500, [(0, light), (.19, mid), (.77, night), (1, "090C20")])
    rect(c, 0, 363, 500, 137)
    glow(c, sun, 358, 85, gold, .65)
    for _ in range(420):
        v = rng.random()**1.7
        py = 364 + 132*v
        px = rng.random()*500
        inside = abs(px-sun) < 14 + 58*v
        ink(c, "FFF5C1" if inside else WHITE, rng.uniform(.15, .95) * (1 if inside else .18))
        rect(c, px, py, rng.uniform(2, 30), .45+v*1.35)
    for side in (-1, 1):
        c.save()
        if side == 1:
            c.translate(500, 0)
            c.scale(-1, 1)
        ink(c, "090B1D")
        c.move_to(0, 500)
        length = rng.randrange(148, 237)
        for px in range(0, length):
            ground = 349+px*.57+math.sin(px/33)*7
            c.line_to(px, ground+rng.uniform(-1, 2))
            if rng.random() < .22:
                tree = (1-px/length)*rng.uniform(20, 92)
                for k in range(5):
                    c.line_to(px-tree*.093*(1-k/6), ground-tree*(k*.18))
                    c.line_to(px, ground-tree*(k*.18+.28))
                    c.line_to(px+tree*.093*(1-k/6), ground-tree*(k*.18))
                    c.line_to(px, ground-tree*(k*.18))
                c.line_to(px, ground)
        c.line_to(length+83, 501)
        c.close_path()
        c.fill()
        c.restore()
    ink(c, WHITE, .18)
    rounded(c, 0, 0, 500, 500, 23)
    c.set_line_width(1.7)
    c.stroke()
    c.restore()


def brand(c, x, y, k, accent):
    c.save()
    c.translate(x, y)
    c.scale(k, k)
    ink(c, accent)
    for i, h in enumerate((10, 23, 33, 17, 26)):
        line(c, [(i*7, -h/2), (i*7, h/2)], 4)
    label(c, "ZERO", 47, 7, 20, WHITE, bold=True)
    label(c, "MUSIC", 118, 7, 20, SOFT)
    c.restore()


def bluetooth(c, x, y, k, color):
    c.save()
    c.translate(x, y)
    c.scale(k, k)
    ink(c, color)
    line(c, [(-7, -7), (7, 6), (0, 13), (0, -13), (7, -6), (-7, 7)], 2.4)
    c.restore()


def device(c, x, y, k, hdmi, color):
    c.save()
    c.translate(x, y)
    c.scale(k, k)
    ink(c, color)
    if hdmi:
        rounded(c, -14, -10, 28, 18, 3)
        c.set_line_width(2)
        c.stroke()
        line(c, [(-7, 12), (7, 12)], 2)
    else:
        line(c, [(-12, -4), (-7, -4), (0, -10), (0, 10), (-7, 4), (-12, 4), (-12, -4)])
        for r in (7, 12):
            c.arc(0, 0, r, -.68, .68)
            c.stroke()
    c.restore()


def buttons(c, cx, cy, k, playing, enabled):
    c.save()
    c.translate(cx, cy)
    c.scale(k, k)
    ink(c, WHITE if enabled else MUTED)
    disc(c, 0, 0, 37)
    ink(c, "11121C")
    if playing:
        for x in (-7, 7):
            rounded(c, x-3.5, -12, 7, 24, 2)
            c.fill()
    else:
        c.move_to(-8, -14)
        c.line_to(15, 0)
        c.line_to(-8, 14)
        c.fill()
    for side in (-1, 1):
        c.save()
        c.scale(side, 1)
        ink(c, WHITE if enabled else MUTED)
        c.move_to(99, -11)
        c.line_to(115, 0)
        c.line_to(99, 11)
        c.fill()
        line(c, [(117, -10), (117, 10)], 3.5)
        c.restore()
    c.restore()


def elapsed(ms):
    minutes, seconds = divmod(max(0, int(ms))//1000, 60)
    return f"{minutes}:{seconds:02d}"


class Scene:
    def __init__(self, data, w, h):
        self.small = w <= 540 or h < 300
        self.w, self.h = w, h
        self.scale = min(w/320, h/170) if self.small else min(w/1280, h/720)
        self.dx = (w-(320 if self.small else 1280)*self.scale)/2
        self.dy = (h-(170 if self.small else 720)*self.scale)/2
        self.controls = (228, 140, .48) if self.small else (880, 552, 1)
        key = "|".join(data[k] for k in ("title", "artist", "album"))
        seed = int.from_bytes(hashlib.sha256(key.encode()).digest()[:4])
        palette = THEMES[seed % len(THEMES)]
        self.accent = palette[-1]
        self.bg = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
        c = cairo.Context(self.bg)
        gradient(c, 0, h, [(0, "10111D"), (1, "07080F")])
        c.paint()
        self.transform(c)
        c.set_antialias(cairo.ANTIALIAS_BEST)
        if self.small:
            c.scale(.25, .25)
        glow(c, 226, 290, 692, palette[1], .45)
        glow(c, 188, 590, 488, palette[2], .16)
        glow(c, 1170, 23, 535, palette[1], .14)
        if self.small:
            c.scale(4, 4)
        title = data["title"] or "Bluetooth"
        artist = data["artist"] or (data["phone"] if not data["title"] else "")
        output = data.get("output") or "Аудио"
        tv = output == "HDMI"
        if self.small:
            brand(c, 13, 15, .525, self.accent)
            n = label(c, output, 309, 19, 10, SOFT, 69, True, "right")
            device(c, 300-n, 15, .43, tv, self.accent)
            bluetooth(c, 150, 15, .49, self.accent)
            label(c, data["phone"], 159, 19, 10, SOFT, 72)
            artwork(c, 11, 42, 114, palette, seed)
            label(c, title, 139, 65, 17, WHITE, 170, True, minimum=12)
            label(c, artist, 139, 84, 12, SOFT, 170, minimum=10)
        else:
            brand(c, 74, 65, 1, self.accent)
            n = label(c, output, 1207, 72, 18, WHITE, 178, True, "right")
            device(c, 1184-n, 65, .93, tv, self.accent)
            ink(c, MUTED, .45)
            line(c, [(1143-n, 53), (1143-n, 77)], 1)
            n2 = label(c, data["phone"], 1113-n, 72, 18, SOFT, 280, align="right")
            bluetooth(c, 1093-n-n2, 65, .88, self.accent)
            for i in range(15, 0, -1):
                ink(c, "03040B", .037)
                rounded(c, 92-i*1.7, 170-i, 436+i*3.4, 436+i*3.3, 21+2*i)
                c.fill()
            artwork(c, 92, 161, 436, palette, seed)
            label(c, title, 605, 301, 56, WHITE, 573, True, minimum=34)
            label(c, artist, 607, 351, 29, SOFT, 571, minimum=21)
            if data["album"] and data["album"] != title:
                label(c, data["album"], 608, 389, 19, MUTED, 567)
        buttons(c, *self.controls, data["playing"], bool(data["control"]))
        self.track = (139, 99, 170, 3, 9) if self.small else (609, 444, 550, 5, 17)
        self.badge = (140, 38, .50) if self.small else (610, 207, 1.0)
        self.regions = ([(136, 28, 172, 18), (134, 92, 180, 31)] if self.small else
                        [(600, 183, 370, 48), (596, 427, 578, 67)])

    def transform(self, c):
        c.translate(self.dx, self.dy)
        c.scale(self.scale, self.scale)

    def paint(self, c, data, now):
        c.save()
        c.set_source_surface(self.bg, 0, 0)
        c.paint()
        self.transform(c)
        x, y, k = self.badge
        c.save()
        c.translate(x, y)
        c.scale(k, k)
        ink(c, self.accent)
        for i in range(5):
            h = (6+15*(.5+.5*math.sin(5.5*now+2.3*i))) if data["playing"] else 5
            line(c, [(3+i*6, -h/2), (3+i*6, h/2)], 3.2)
        label(c, "СЕЙЧАС ИГРАЕТ" if data["playing"] else "НА ПАУЗЕ", 43, 6, 16, self.accent, bold=True)
        c.restore()
        x, y, width, thickness, size = self.track
        duration = data["duration"]
        pos = data["anchor"] + (max(0, now-data["since"])*1000 if data["playing"] else 0)
        ink(c, WHITE, .19)
        line(c, [(x, y), (x+width, y)], thickness)
        ink(c, self.accent)
        if duration and data.get("position") is not None:
            pos = min(duration, pos)
            end = x+width*pos/duration
            line(c, [(x, y), (end, y)], thickness)
            disc(c, end, y, thickness*1.05)
            label(c, elapsed(pos), x, y+size*1.85, size, SOFT)
            label(c, elapsed(duration), x+width, y+size*1.85, size, MUTED, align="right")
        else:
            label(c, "Bluetooth Audio", x, y+size*1.85, size, SOFT)
        c.restore()

    def hit(self, px, py, playing):
        cx, cy, k = self.controls
        x, y = ((px-self.dx)/self.scale-cx)/k, ((py-self.dy)/self.scale-cy)/k
        for offset, action in [(-108, "Previous"), (0, "Pause" if playing else "Play"), (108, "Next")]:
            if abs(x-offset) < 48 and abs(y) < 45:
                return action
        return None


def show(statefile, tv):
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_foreign("cairo")
    from gi.repository import Gdk, GLib, Gtk
    import blue

    ok, _ = Gtk.init_check(None)
    if not ok:
        raise RuntimeError("Wayland display unavailable")
    window = Gtk.Window(title="ZERO Music")
    window.set_decorated(False)
    window.set_default_size(320, 170)
    area = Gtk.DrawingArea()
    window.add(area)
    data = json.loads(statefile.read_text())
    scene = None
    changed = statefile.stat().st_mtime_ns
    tick_count = 0
    retry = False

    def draw(widget, ctx):
        nonlocal scene
        w, h = widget.get_allocated_width(), widget.get_allocated_height()
        if not scene or (scene.w, scene.h) != (w, h):
            scene = Scene(data, w, h)
        scene.paint(ctx, data, time.monotonic())
        return True

    def tick():
        nonlocal data, scene, changed, tick_count, retry
        tick_count += 1
        if tick_count % 3 == 0:
            try:
                stamp = statefile.stat().st_mtime_ns
                if stamp != changed:
                    new = json.loads(statefile.read_text())
                    if any(data.get(k) != v for k, v in new.items() if k not in ("position", "since", "anchor")):
                        scene = None
                    data, changed = new, stamp
                    area.queue_draw()
            except (OSError, ValueError):
                retry = True
                Gtk.main_quit()
                return False
        if scene and data["playing"]:
            for index, (x, y, w, h) in enumerate(scene.regions):
                if index == 1 and tick_count % 4:
                    continue
                area.queue_draw_area(int(scene.dx+x*scene.scale), int(scene.dy+y*scene.scale),
                                     math.ceil(w*scene.scale)+1, math.ceil(h*scene.scale)+1)
        return True

    def act(action):
        if action and data["control"]:
            try:
                blue.command(blue.system_bus(), data["control"], action)
            except GLib.Error as exc:
                print("AVRCP:", exc, flush=True)

    def key(_, event):
        name = Gdk.keyval_name(event.keyval)
        if name in ("Escape", "q", "Q", "BackSpace"):
            Gtk.main_quit()
        elif name in ("space", "Return", "AudioPlay", "AudioPause"):
            act("Pause" if data["playing"] else "Play")
        elif name in ("Left", "a", "A", "AudioPrev"):
            act("Previous")
        elif name in ("Right", "d", "D", "AudioNext"):
            act("Next")
        return True

    def clicked(_, event):
        if scene:
            act(scene.hit(event.x, event.y, data["playing"]))

    def fullscreen(*_):
        screen = window.get_screen()
        display = screen.get_display()
        sizes = []
        for i in range(display.get_n_monitors()):
            geo = display.get_monitor(i).get_geometry()
            sizes.append((geo.width*geo.height, i))
        if sizes:
            monitor = (max if tv else min)(sizes)[1]
            window.fullscreen_on_monitor(screen, monitor)
        else:
            window.fullscreen()
        return False

    area.connect("draw", draw)
    area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
    area.connect("button-press-event", clicked)
    window.connect("key-press-event", key)
    window.connect("destroy", Gtk.main_quit)
    window.get_screen().connect("monitors-changed", fullscreen)
    fullscreen()
    window.show_all()
    GLib.timeout_add(125, tick)
    Gtk.main()
    return int(retry)


if __name__ == "__main__":
    sys.exit(show(Path(sys.argv[1]), sys.argv[2] == "tv"))
