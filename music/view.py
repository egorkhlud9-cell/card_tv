#!/usr/bin/python3
"""Cairo player with a shared-memory Wayland presenter and GTK fallback."""

import hashlib
import json
import math
from pathlib import Path
import random
import subprocess
import os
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


def artwork(c, x, y, size, palette, seed,wide=False):
    """An offline, track-specific illustration. Nothing is fetched from the phone or the web."""
    night, mid, light, gold, _ = palette
    rng = random.Random(seed)
    c.save()
    c.translate(x, y)
    c.scale(size/500, 720/500 if wide else size/500)
    rounded(c, 0, 0, 500, 500, 0 if wide else 23)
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
    c.save()
    if wide:
        c.translate(sun,0)
        c.scale(720/1280,1)
        c.translate(-sun,0)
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
    if wide:
        c.restore()
        return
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


def elapsed(ms):
    minutes, seconds = divmod(max(0, int(ms))//1000, 60)
    return f"{minutes}:{seconds:02d}"


def sleeve(c, x, y, size, palette, seed, cover):
    if cover:
        try:
            img = cover if isinstance(cover,cairo.ImageSurface) else cairo.ImageSurface.create_from_png(cover)
            c.save()
            rounded(c,x,y,size,size,size*.046)
            c.clip()
            c.translate(x,y)
            c.scale(size/img.get_width(),size/img.get_height())
            c.set_source_surface(img)
            c.paint()
            c.restore()
            return
        except (cairo.Error,OSError):
            pass
    artwork(c,x,y,size,palette,seed)


def vinyl(c,x,y,r,accent):
    c.save()
    c.translate(x,y)
    ink(c,"030409",.86)
    disc(c,0,9,r+2)
    g = cairo.LinearGradient(-.7*r,-r,.36*r,r)
    for t,col in [(0,"080911"),(.34,"161622"),(.51,"090913"),(.65,"343648"),
                  (.71,"161620"),(.83,"07080E"),(.97,"202130"),(1,"14151F")]:
        g.add_color_stop_rgb(t,*rgb(col))
    c.set_source(g)
    disc(c,0,0,r)
    for n in range(35):
        ink(c,WHITE if n%4 else accent,.13 if n%5 else .22)
        c.arc(0,0,r-4-3.1*n,0,math.tau)
        c.set_line_width(.75)
        c.stroke()
    ink(c,accent,.4)
    c.arc(0,0,r,-1,1.3)
    c.set_line_width(1)
    c.stroke()
    c.restore()


def wrap_title(c, text, width):
    c.select_font_face("DejaVu Sans",cairo.FONT_SLANT_NORMAL,cairo.FONT_WEIGHT_BOLD)
    c.set_font_size(43)
    if c.text_extents(text).x_advance<=width:
        return [text]
    for i in range(len(text),0,-1):
        if c.text_extents(text[:i]).x_advance<=width:
            break
    br=text.rfind(" ",0,i+1)
    if br < i*.54:
        br=i
    return [text[:br],text[br:].lstrip()]


def caption(c, text, x,y, color, size=14, tracking=2):
    for letter in text:
        x += 8 if letter==" " else label(c,letter,x,y,size,color,bold=True)+tracking


def cover_theme(path, fallback):
    if not path:
        return fallback
    try:
        import colorsys
        image=path if isinstance(path,cairo.ImageSurface) else cairo.ImageSurface.create_from_png(path)
        # Sample a sparse grid. Weight chroma but keep dominant shades.
        pixels=memoryview(image.get_data()).cast("I")
        bins={}
        for y in range(0,image.get_height(),max(1,image.get_height()//24)):
            for x in range(0,image.get_width(),max(1,image.get_width()//24)):
                v=pixels[y*(image.get_stride()//4)+x]
                h,s,b=colorsys.rgb_to_hsv(*(((v>>i)&255)/255 for i in (16,8,0)))
                if s>.12 and b>.15:
                    k=round(h*24)%24
                    bins[k]=bins.get(k,0)+s*b
        if not bins:
            return ("151A21","425264","8397AC","B3BACE","D7E6FA")
        hue=max(bins,key=bins.get)/24
        def tone(offset,s,v):
            return "".join(f"{round(c*255):02X}" for c in colorsys.hsv_to_rgb((hue+offset)%1,s,v))
        return tone(0,.64,.19),tone(0,.72,.55),tone(.06,.64,.85),tone(-.07,.42,.98),tone(0,.37,1)
    except (OSError,cairo.Error,ValueError):
        return fallback


def sky_icon(c,x,y,code,day):
    c.save()
    c.translate(x,y)
    if code in (0,1,2):
        ink(c,"FFDC95" if day else "D9DFFF")
        if day:
            disc(c,0,0,7)
            for i in range(8):
                c.rotate(math.pi/4)
                line(c,[(10,0),(13,0)],2)
        else:
            c.arc(0,0,11,.1,4.59)
            c.arc_negative(8,-8,10,3.46,1.26)
            c.fill()
        if code==0:
            c.restore()
            return
        c.translate(5,5)
    ink(c,"D2DFF3")
    disc(c,-7,0,6)
    disc(c,0,-4,8)
    disc(c,8,0,6)
    rect(c,-7,-3,15,9)
    ink(c,"A6DBFF")
    if code>=95:
        line(c,[(2,5),(-3,11),(2,11),(-1,16)],2)
    elif code in (45,48):
        line(c,[(-10,10),(10,10)],2)
    elif code>=51:
        for i in (-7,0,7):
            if 71<=code<=77 or code in (85,86):
                disc(c,i,11,1.8)
            else:
                line(c,[(i,9),(i-2,13)],2)
    c.restore()


def widgets(c,data,nature=False):
    weather=data.get("weather")
    clock=data.get("clock") or time.strftime("%H:%M")
    if nature:
        ink(c,"070D20",.52)
        width=386 if weather else 120
        rounded(c,1234-width,29,width,60,28)
        c.fill()
    label(c,clock,1211,68,26,WHITE,93,True,"right")
    if weather:
        city,temp,code,day=weather
        ink(c,SOFT,.35)
        line(c,[(1106,47),(1106,71)],1)
        n=label(c,f"{temp}°",1084,67,23,WHITE,63,True,"right")
        sky_icon(c,1060-n,59,code,day)
        label(c,city,1035-n,66,19,SOFT,155,align="right",minimum=16)


class Scene:
    def __init__(self,data,w,h):
        self.small = w<=540 or h<300
        self.w,self.h=w,h
        self.scale=min(w/320,h/170) if self.small else min(w/1280,h/720)
        self.dx=(w-(320 if self.small else 1280)*self.scale)/2
        self.dy=(h-(170 if self.small else 720)*self.scale)/2
        cover=None
        if data.get("cover"):
            try:
                cover=cairo.ImageSurface.create_from_png(data["cover"])
            except (cairo.Error,OSError):
                pass
        key="|".join(data[k] for k in ("title","artist","album"))
        seed=int.from_bytes(hashlib.sha256(key.encode()).digest()[:4])
        palette=cover_theme(cover,THEMES[seed%len(THEMES)])
        self.landscape=not self.small and data.get("scene")=="nature"
        self.tint=palette[2]
        self.accent=palette[-1]
        self.bg=cairo.ImageSurface(cairo.FORMAT_RGB24,w,h)
        c=cairo.Context(self.bg)
        gradient(c,0,h,[(0,"11111C"),(1,"06070C")])
        c.paint()
        self.transform(c)
        c.save()
        if self.small:
            c.scale(.25,.25)
        glow(c,200,270,640,palette[1],.60)
        glow(c,210,542,434,palette[2],.18)
        glow(c,1150,40,690,palette[1],.19)
        c.restore()
        title=data["title"] or "Bluetooth"
        artist=data["artist"] or (data["phone"] if not data["title"] else "")
        output=data.get("output") or "Аудио"
        tv=output=="HDMI"
        if self.landscape:
            artwork(c,0,0,1280,palette,seed,True)
            shade=cairo.LinearGradient(0,480,0,720)
            shade.add_color_stop_rgba(0,.01,.02,.08,0)
            shade.add_color_stop_rgba(1,.01,.02,.08,.92)
            c.set_source(shade)
            rect(c,0,480,1280,240)
            label(c,title,640,618,34,WHITE,1050,True,"center",24)
            label(c,artist,640,659,21,SOFT,1000,align="center")
            widgets(c,data,True)
            self.halo=[(0,0,1280,162)]
            self.regions=self.halo
            self.dirty=[(0,0,w,int(self.dy+163*self.scale)+2)]
            return
        if self.small:
            brand(c,12,16,.51,self.accent)
            n=label(c,output,309,20,10,SOFT,68,True,"right")
            device(c,299-n,16,.44,tv,self.accent)
            bluetooth(c,131,16,.49,self.accent)
            label(c,data["phone"],140,20,10,SOFT,91)
            sleeve(c,11,43,112,palette,seed,cover)
            label(c,title,136,59,17,WHITE,174,True,minimum=12)
            label(c,artist,136,77,12,SOFT,174,minimum=10)
        else:
            brand(c,66,59,1,self.accent)
            if data.get("scene")=="video":
                label(c,data.get("movie") or "Видео",638,65,18,SOFT,340,align="center")
            widgets(c,data)
            ink(c,WHITE,.095)
            line(c,[(66,110),(1212,110)],1)
            vinyl(c,350,368,206,self.accent)
            for i in range(9,0,-1):
                ink(c,"030409",.065)
                rounded(c,83-i*1.8,161-i,430+i*3.6,430+i*3.6,20+i*2)
                c.fill()
            sleeve(c,83,153,430,palette,seed,cover)
            lines=wrap_title(c,title,561)
            if len(lines)==1:
                label(c,title,614,275,56,WHITE,562,True,minimum=41)
            else:
                for i,t in enumerate(lines):
                    label(c,t,614,234+46*i,43,WHITE,562,True,minimum=35)
            label(c,artist,617,326,29,SOFT,558,minimum=22)
            album=data["album"]
            if album and album!=title:
                label(c,album,619,359,18,MUTED,556)
        self.track=(137,119,170,2.4,9) if self.small else (620,515,552,4.2,17)
        self.badge=(136,37,.48) if self.small else (620,166,1)
        x,y,k=self.badge
        c.save()
        c.translate(x,y)
        c.scale(k,k)
        caption(c,"СЕЙЧАС ИГРАЕТ" if data["playing"] else "НА ПАУЗЕ",43,6,self.accent,16,1.45)
        c.restore()
        self.regions=([(133,28,21,17),(131,85,183,59)] if self.small else
                      [(611,147,44,41),(607,393,579,164)])
        self.halo=[] if self.small else [(0,0,640,180),(0,180,85,380),
                                        (0,560,640,160),(511,180,129,380)]
        # Rasterize once at backing resolution. Frames only translate two sprites.
        self.lights=[]
        if self.halo:
            r=round(172*self.scale)
            for color in (self.accent,self.tint):
                img=cairo.ImageSurface(cairo.FORMAT_ARGB32,2*r,2*r)
                glow(cairo.Context(img),r,r,r,color,.30)
                self.lights.append(img)
        self.regions.extend(self.halo)
        self.dirty=[(int(self.dx+x*self.scale),int(self.dy+y*self.scale),
                     math.ceil(a*self.scale)+2,math.ceil(b*self.scale)+2)
                    for x,y,a,b in self.regions]

    def transform(self,c):
        c.translate(self.dx,self.dy)
        c.scale(self.scale,self.scale)

    def paint(self,c,data,now,levels=None,quiet=False):
        c.save()
        c.set_source_surface(self.bg,0,0)
        c.paint()
        self.transform(c)
        if self.landscape:
            if data["playing"]:
                for i in range(32):
                    t=now*.18+i*19
                    if 640+609*math.sin(t*.19)>840:
                        continue
                    ink(c,WHITE,.38+.25*math.sin(t*3))
                    disc(c,640+609*math.sin(t*.19),76+61*math.cos(t*.32+i),1+i%3*.45)
            c.restore()
            return
        if self.halo and data["playing"]:
            c.save()
            c.rectangle(0,0,640,720)
            c.rectangle(83,153,430,430)
            c.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
            c.clip()
            t=now*.27
            for sign,img in zip((1,-1),self.lights):
                x=280+sign*184*math.sin(t)
                y=360+sign*182*math.cos(t)
                x,y=c.user_to_device(x,y)
                c.save()
                c.identity_matrix()
                c.set_source_surface(img,round(x)-img.get_width()//2,round(y)-img.get_height()//2)
                c.paint()
                c.restore()
            c.restore()
        x,y,k=self.badge
        c.save()
        c.translate(x,y)
        c.scale(k,k)
        ink(c,self.accent)
        energy=levels[-5:] if levels and not quiet and data["playing"] else None
        for i in range(5):
            h=(4+energy[i]*.09 if energy else (8,17,22,12,17)[i]) if data["playing"] else 5
            line(c,[(3+i*6,-h/2),(3+i*6,h/2)],3.3)
        c.restore()
        x,y,width,thickness,size=self.track
        duration=data["duration"]
        pos=data["anchor"]+(max(0,now-data["since"])*1000 if data["playing"] else 0)
        if not levels and data["playing"] and not self.small:
            # Three cubic ribbons share the same endpoints and move out of phase.
            for j in range(3):
                t=now*.73+j*.89
                a,b=math.sin(t)*32,math.cos(t*.74)*25
                ink(c,self.accent,.20+j*.12)
                c.set_line_width(1.9)
                c.move_to(x,450)
                c.curve_to(x+108,450+a,x+185,450-b,x+271,450-a*.42)
                c.curve_to(x+355,450+a*.19,x+465,450+b,x+width,450)
                c.stroke()
        # 48 recent stereo peaks. No synthetic beats or local microphone input.
        if levels and not quiet and data["playing"]:
            cy,amp,stroke=(97,6,1.65) if self.small else (450,31,4)
            for i,peak in enumerate(levels):
                a=(i+.5)/len(levels)
                px=x+width*a
                ink(c,self.accent,.24+.73*a)
                rad=.4+(peak/255)*amp
                line(c,[(px,cy-rad),(px,cy+rad)],stroke)
        ink(c,WHITE,.19)
        line(c,[(x,y),(x+width,y)],thickness)
        ink(c,self.accent)
        if duration and data.get("position") is not None:
            pos=min(duration,pos)
            end=x+width*pos/duration
            line(c,[(x,y),(end,y)],thickness)
            disc(c,end,y,thickness*1.34)
            label(c,elapsed(pos),x,y+size*1.85,size,SOFT)
            label(c,elapsed(duration),x+width,y+size*1.85,size,MUTED,align="right")
        else:
            label(c,"Bluetooth Audio",x,y+size*1.85,size,SOFT)
        c.restore()


def state_key(data):
    return tuple(data.get(k) for k in ("title","artist","album","phone","output","playing",
                                       "control","codec","rate","cover","scene","movie","weather","clock"))


def action(data,which):
    if not which:
        return
    from gi.repository import GLib
    import blue
    try:
        if data["control"] and which in ("Pause","Play"):
            blue.command(blue.system_bus(),data["control"],which)
    except (GLib.Error,OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
        print("Controls:",exc,flush=True)


def native(statefile,tv):
    import ctypes as ct
    config=Path.home()/".config/zero-music"
    lite=bool(os.environ.get("ZERO_LITE"))
    import covers
    lib=ct.CDLL(str(Path(__file__).with_name("screen.so")))
    dims=(ct.c_int*2)()
    lib.zm_pixels.restype=ct.c_void_p
    lib.zm_present.restype=None
    if lib.zm_start(int(tv),dims):
        return 12
    w,h=dims
    buffers=[]
    for i in range(2):
        mem=(ct.c_ubyte*(w*h*4)).from_address(lib.zm_pixels(i))
        buffers.append(cairo.ImageSurface.create_for_data(mem,cairo.FORMAT_RGB24,w,h,w*4))
    panel=None
    if tv and hasattr(lib,"zm_video_show"):
        import atexit
        import signal
        from film import Panel
        panel=Panel(lib,statefile)
        atexit.register(panel.sync,{})
        signal.signal(signal.SIGTERM,lambda *_: sys.exit(0))
    versions=[0,0]
    generation=0
    from weather import Widgets
    status=Widgets(statefile)
    loader=covers.Loader(statefile)
    scene=data=previous=None
    last_stamp=next_frame=next_check=0
    interval=.05 if w<=900 else 1/15
    quiet=False
    flag=config/"quiet"
    while True:
        # Poll shared slots only for active video. Wayland also wakes on release.
        delay=6 if panel and panel.live and data["playing"] else 250
        event=lib.zm_wait(max(0,min(delay,math.ceil((next_frame-time.monotonic())*1000))))
        if event<0:
            return 0 if event==-1 else 3
        if data and event==1:
            action(data,"Pause" if data["playing"] else "Play")
        now=time.monotonic()
        if panel and panel.live and now<next_check:
            panel.pump(now)
            continue
        if now<next_frame:
            continue
        next_frame=now+(interval if data and data["playing"] and w>540 else .2)
        if now>=next_check:
            next_check=now+.15
            stamp=statefile.stat().st_mtime_ns
            if stamp!=last_stamp:
                data=json.loads(statefile.read_text())
                last_stamp=stamp
            if panel:
                was_live=panel.live
                panel.sync(data)
                if was_live and not panel.live:
                    # Restore the entire previous artwork, even when the title
                    # and the currently cached Cairo image are unchanged.
                    previous=last_paint=None
            if panel and panel.pump(now):
                scene=None
                for worker in (loader.proc,status.worker):
                    if worker:
                        worker.poll()
                next_frame=next_check
                continue
            data["cover"]=loader.poll(data,now) if data.get("scene")!="nature" else None
            if tv:
                status.update(data,now)
            quiet=lite or flag.exists()
        key=state_key(data)
        if data.get("movie")=="Клип" and (not panel or not panel.path):
            next_frame=now+.25
            continue
        if not scene or key!=previous:
            scene=None
            scene=Scene(data,w,h)
            previous=key
            generation+=1
            last_paint=None
        levels=None
        if data.get("buffered") and data["playing"] and not quiet:
            import bridge
            sample=bridge.meter()
            if sample:
                levels=sample["levels"]
        tick=int(now) if data["playing"] and data["duration"] else 0
        signature=(levels,tick,quiet,data["anchor"],now if data["playing"] and scene.halo else 0)
        if signature==last_paint:
            continue
        index=lib.zm_free()
        if index<0:
            continue
        layer=buffers[index]
        ctx=cairo.Context(layer)
        full=versions[index]!=generation
        if not full:
            for region in scene.dirty:
                ctx.rectangle(*region)
            ctx.clip()
        scene.paint(ctx,data,now,levels,quiet)
        layer.flush()
        regions=[v for area in scene.dirty for v in area]
        lib.zm_present(index,(ct.c_int*len(regions))(*regions),0 if full else len(scene.dirty))
        if not any(versions) and hasattr(lib,"zm_geometry"):
            lib.zm_geometry.restype=None
            lib.zm_geometry(dims)
            try:
                marker=statefile.parent/"display-ready"
                tmp=marker.with_suffix(".tmp")
                tmp.write_text(f"{os.getpid()} {dims[0]}x{dims[1]}")
                tmp.replace(marker)
            except OSError:
                pass
        versions[index]=generation
        last_paint=signature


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
    import covers
    from weather import Widgets
    status=Widgets(statefile)
    loader=covers.Loader(statefile)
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
                new = json.loads(statefile.read_text()) if stamp!=changed else data.copy()
                new["cover"]=loader.poll(new,time.monotonic())
                if tv:
                    status.update(new,time.monotonic())
                if new!=data:
                    if state_key(data)!=state_key(new):
                        scene = None
                    data, changed = new, stamp
                    area.queue_draw()
            except (OSError, ValueError):
                retry = True
                Gtk.main_quit()
                return False
        if scene and data["playing"]:
            for index, (x, y, w, h) in enumerate(scene.regions):
                if index == 0 or tick_count % 3:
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
        return True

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
    window.connect("key-press-event", key)
    window.connect("destroy", Gtk.main_quit)
    window.get_screen().connect("monitors-changed", fullscreen)
    fullscreen()
    window.show_all()
    GLib.timeout_add(340, tick)
    Gtk.main()
    return int(retry)


if __name__ == "__main__":
    path,tv=Path(sys.argv[1]),sys.argv[2]=="tv"
    os.nice(10)
    if not os.environ.get("ZERO_USE_GTK") and Path(__file__).with_name("screen.so").exists():
        try:
            rc=native(path,tv)
            if rc!=12:
                sys.exit(rc)
        except (OSError,ValueError,cairo.Error) as exc:
            print("Wayland:",exc,flush=True)
        os.environ["ZERO_USE_GTK"]="1"
        os.execv(sys.executable,[sys.executable,"-B",*sys.argv])
    sys.exit(show(path,tv))
