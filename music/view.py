#!/usr/bin/python3
"""Cairo player with a shared-memory Wayland presenter and GTK fallback."""

import hashlib
from functools import lru_cache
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


@lru_cache(maxsize=96)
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
        sky_icon(c,1053-n,59,code,day)
        label(c,city,1026-n,66,19,SOFT,155,align="right",minimum=16)


def image_fit(c,img,x,y,w,h,quality=cairo.FILTER_BILINEAR):
    c.save()
    c.rectangle(x,y,w,h)
    c.clip()
    c.translate(x,y)
    c.scale(w/img.get_width(),h/img.get_height())
    c.set_source_surface(img)
    c.get_source().set_extend(cairo.EXTEND_PAD)
    c.get_source().set_filter(quality)
    c.paint()
    c.restore()


def picture(name):
    try:
        return cairo.ImageSurface.create_from_png(str(name))
    except (OSError,cairo.Error,ValueError):
        return None


def fallback_art(seed):
    art=picture(Path(__file__).with_name("dusk.png"))
    index=seed%(len(THEMES)+1)
    if art is not None and index<len(THEMES):
        # Only the bundled illustration is tinted. Album art stays untouched.
        accent=THEMES[index]
        ctx=cairo.Context(art)
        ctx.set_operator(cairo.OPERATOR_HSL_COLOR)
        gradient(ctx,0,art.get_height(),[(0,accent[1]),(.53,accent[2]),(1,accent[0])])
        ctx.paint_with_alpha(.86)
    return art


def ambient(c,art,palette,w,h):
    # Blur a tiny colour map just once per track. Pad around its edges.
    if art:
        tile=cairo.ImageSurface(cairo.FORMAT_RGB24,8,6)
        image_fit(cairo.Context(tile),art,0,0,8,6,cairo.FILTER_BEST)
        image_fit(c,tile,0,0,w,h)
    shade=cairo.LinearGradient(0,0,w*.5,h)
    for pos,alpha in ((0,.69),(.46,.79),(1,.96)):
        shade.add_color_stop_rgba(pos,.027,.025,.048,alpha)
    c.set_source(shade)
    c.paint()
    glow(c,w*.27,h*.42,w*.45,palette[1],.43)
    glow(c,w*.98,h*1.14,w*.5,palette[2],.14)


def dust(c,t):
    # Tide, stars and cottage light are the only moving parts of the painting.
    for i in range(22):
        x,y=36+(i*157)%509,20+(i*113)%119
        a=.5+.5*math.sin(1.2*t+6.9*i)
        ink(c,WHITE,.14+.65*a)
        disc(c,x,y,.6+.65*a)
    phase=(t%16)/2.4
    if phase<1:
        x,y=436-190*phase,26+96*phase
        for i in range(15):
            ink(c,WHITE,.66*(1-i/15)*math.sin(phase*math.pi))
            line(c,[(x+3*i,y-1.5*i),(x+3*i+3,y-1.5*i-1.5)],1.2)
    glow(c,1075,247,37,"FFAD5A",.16+.065*math.sin(t*1.2))
    for i in range(11):
        u=(.5+.5*math.sin(t*.92+i*31))
        x,y=275+((i*73)%242)+u*10,450+(31*i)%58
        ink(c,"B6FFF8",.07+.22*u)
        line(c,[(x,y),(x+3+13*u,y-.5)],1.4)


def headphones(c,x,y,k,color):
    c.save()
    c.translate(x,y)
    c.scale(k,k)
    ink(c,color)
    c.arc(0,0,10,math.pi,math.tau)
    c.set_line_width(2)
    c.stroke()
    for x0 in (-11,6):
        rounded(c,x0,-1,5,10,2)
        c.fill()
    c.restore()


def folder_icon(c,x,y,color):
    c.save()
    c.translate(x,y)
    ink(c,color)
    line(c,[(-13,10),(-13,-10),(-4,-10),(0,-6),(13,-6),(13,10),(-13,10)],2)
    line(c,[(-13,-3),(12,-3)],2)
    c.restore()


def menu(c,d,p):
    accent="86F7CE"
    gradient(c,0,170,[(0,"11262F"),(1,"080D19")])
    c.paint()
    glow(c,40,-12,187,"0F755F",.47)
    glow(c,293,151,134,"423074",.46)
    headphones(c,19,17,.67,accent)
    listing=p["page"]=="list"
    label(c,"Моя музыка" if listing else "Источник",36,22,14,WHITE,185,True)
    if listing:
        n=p["count"]
        label(c,f"{p['index']+1} / {n}" if n else "0",307,21,11,SOFT,80,False,"right")
        if not n:
            folder_icon(c,160,63,accent)
            label(c,"Ищу музыку…" if p.get("scanning") else "Папка пуста",160,96,16,WHITE,285,True,"center")
            if not p.get("scanning"):
                label(c,"Добавь треки в ~/Music",160,117,12,SOFT,285,False,"center")
        for idx,title in enumerate(p["rows"]):
            y=34+idx*34
            sel=idx+p["offset"]==p["index"]
            color="062722" if sel else WHITE
            if sel:
                ink(c,accent)
                rounded(c,9,y,302,31,9)
                c.fill()
            label(c,str(idx+p["offset"]+1).zfill(2),18,y+20,10,"1C564D" if sel else MUTED,31,True)
            label(c,title,51,y+21,13,color,247,sel,minimum=12)
        notice=p.get("notice")
        hint="W/S  Выбор    Enter  Играть    M  Меню" if n else "Enter  Обновить     M  Меню"
        label(c,notice or hint,160,157,11,"FFB9AD" if notice else SOFT,300,False,"center",10)
    else:
        label(c,d.get("clock") or time.strftime("%H:%M"),308,22,13,WHITE,78,True,"right")
        for i,name in enumerate(("Bluetooth","Файлы")):
            x=11+i*153
            active=i==p["selected"]
            face="093029" if active else WHITE
            ink(c,accent if active else "2A2F46",1 if active else .85)
            rounded(c,x,38,144,90,14)
            c.fill()
            if i==0:
                bluetooth(c,x+72,67,1.04,face)
            else:
                folder_icon(c,x+72,67,face)
            label(c,name,x+72,108,15,face,137,True,"center")
        label(c,"A/D  Выбор      Enter  Открыть",160,155,11.5,SOFT,295,False,"center")


def pocket_key(data,event,state):
    p=data.get("pocket")
    if not p or not event:
        return False
    if p["page"]=="bt" and event==1:
        return False
    from pocket import dispatch
    dispatch(state.parent,event)
    return True


class Scene:
    def __init__(self,data,w,h):
        self.small=w<=540 or h<300
        self.w,self.h=w,h
        width,height=(320,170) if self.small else (1280,720)
        self.scale=min(w/width,h/height)
        self.dx=(w-width*self.scale)/2
        self.dy=(h-height*self.scale)/2
        self.bg=cairo.ImageSurface(cairo.FORMAT_RGB24,w,h)
        c=cairo.Context(self.bg)
        ink(c,"090A11")
        c.paint()
        self.transform(c)
        key="|".join(data.get(k) or "" for k in ("title","artist","album"))
        seed=int.from_bytes(hashlib.sha256(key.encode()).digest()[:4])
        title=data.get("title") or "Bluetooth"
        artist=data.get("artist") or data.get("phone") or ""
        p=data.get("pocket") if self.small else None
        self.menu=bool(p and p["page"] in ("sources","list"))
        self.landscape=not self.small and data.get("scene")=="nature"
        if self.menu:
            menu(c,data,p)
            self.regions=[(0,0,320,170)]
            self.dirty=[(0,0,w,h)]
            return
        if self.landscape:
            self.accent="88E7D7"
            art=picture(Path(__file__).with_name("coast.png"))
            if art:
                image_fit(c,art,0,0,1280,720)
            else:
                artwork(c,0,0,1280,THEMES[1],seed,True)
            shade=cairo.LinearGradient(0,0,0,720)
            for y,alpha in ((0,.30),(.26,0),(.57,0),(.82,.56),(1,.95)):
                shade.add_color_stop_rgba(y,.006,.02,.055,alpha)
            c.set_source(shade)
            c.paint()
            widgets(c,data,True)
            label(c,title,66,566,45,WHITE,1050,True,minimum=31)
            label(c,artist,68,607,25,"CEE4E6",980,minimum=19)
            self.track=(70,644,1140,3.2,17)
            self.regions=[(28,0,530,158),(1032,205,86,86),(265,436,288,84),(55,631,1170,56)]
        else:
            art=picture(data["cover"]) if data.get("cover") else None
            if not art:
                art=fallback_art(seed)
            palette=cover_theme(art,THEMES[seed%len(THEMES)])
            self.accent=palette[-1]
            ambient(c,art,palette,width,height)
            output=data.get("output") or "Bluetooth"
            if self.small:
                if p:
                    headphones(c,18,16,.64,self.accent)
                    name="Файлы" if p["page"]=="now" else "Bluetooth"
                    label(c,name,34,21,12,WHITE,112,True)
                    label(c,"M  Меню",157,21,10,SOFT,80)
                    if p["page"]=="bt" and not p["connected"]:
                        title="Жду телефон"
                        artist="Подключи Bluetooth"
                else:
                    brand(c,14,16,.51,self.accent)
                label(c,data.get("clock") or time.strftime("%H:%M"),308,21,13,WHITE,58,True,"right")
                if not p or p["page"]=="bt":
                    bluetooth(c,242,16,.47,self.accent)
                elif data.get("playing"):
                    ink(c,self.accent)
                    for i,ht in enumerate((5,11,8)):
                        line(c,[(237+4*i,16-ht/2),(237+4*i,16+ht/2)],2)
                else:
                    ink(c,self.accent)
                    for xpos in (238,243):
                        rect(c,xpos,11,3,10)
                sleeve(c,12,35,122,palette,seed,art)
                label(c,title,147,62,20,WHITE,162,True,minimum=14)
                label(c,artist,148,83,13,SOFT,161,minimum=11)
                self.track=(149,132,156,2.1,10.5)
                self.regions=[(142,90,172,71)]
            else:
                brand(c,72,58,.92,self.accent)
                widgets(c,data)
                vinyl(c,379,364,203,self.accent)
                for j in range(10,0,-1):
                    ink(c,"080407",.047)
                    rounded(c,83-j*2,148-j,450+4*j,450+3*j,22+j)
                    c.fill()
                sleeve(c,83,139,450,palette,seed,art)
                ink(c,WHITE,.21)
                rounded(c,83.5,139.5,449,449,20.5)
                c.set_line_width(1.1)
                c.stroke()
                x=646
                ink(c,self.accent)
                disc(c,x+5,186,4.7)
                caption(c,"СЕЙЧАС ИГРАЕТ" if data.get("playing") else "НА ПАУЗЕ",
                        x+24,191,self.accent,14,2)
                lines=wrap_title(c,title,557)
                if len(lines)==1:
                    label(c,title,x-3,282,62,WHITE,561,True,minimum=40)
                else:
                    for i,t in enumerate(lines):
                        label(c,t,x-2,246+47*i,43,WHITE,561,True,minimum=32)
                label(c,artist,x,342,32,"E2DFE6",558,minimum=23)
                album=data.get("album")
                if album and album.casefold() not in (title.casefold(),artist.casefold()):
                    label(c,album,x,379,20,"B2ABBA",556,minimum=17)
                bluetooth(c,78,656,.76,self.accent)
                n=label(c,artist if not data.get("phone") else data["phone"],99,663,17,SOFT,233)
                device(c,142+n,656,.73,output=="HDMI",self.accent)
                label(c,output,161+n,663,17,SOFT,196)
                self.track=(x,519,558,4,18)
                self.regions=[(633,406,586,165),(664,620,554,60),(533,226,65,278)]
        self.dirty=[(int(self.dx+x*self.scale),int(self.dy+y*self.scale),
                     math.ceil(a*self.scale)+2,math.ceil(b*self.scale)+2)
                    for x,y,a,b in self.regions]

    def transform(self,c):
        c.translate(self.dx,self.dy)
        c.scale(self.scale,self.scale)

    def compact(self):
        # Both Wayland buffers already have a complete copy. Keep only the
        # background patches that the animation can actually overwrite.
        patches=[]
        for x,y,w,h in self.dirty:
            tile=cairo.ImageSurface(cairo.FORMAT_RGB24,w,h)
            ctx=cairo.Context(tile)
            ctx.set_source_surface(self.bg,-x,-y)
            ctx.paint()
            patches.append((x,y,tile))
        self.patches=patches
        self.bg=None

    def paint(self,c,data,now,levels=None,quiet=False):
        c.save()
        if self.bg:
            c.set_source_surface(self.bg,0,0)
            c.paint()
        else:
            for x0,y0,tile in self.patches:
                c.set_source_surface(tile,x0,y0)
                c.rectangle(x0,y0,tile.get_width(),tile.get_height())
                c.fill()
        self.transform(c)
        if self.menu:
            c.restore()
            return
        playing=bool(data.get("playing"))
        t=now if playing else 0
        x,y,width,thickness,size=self.track
        if self.landscape:
            if playing:
                dust(c,t)
        else:
            if playing and not self.small:
                c.save()
                c.rectangle(534,230,62,270)
                c.clip()
                glow(c,549,364+84*math.sin(t*.62),55,self.accent,.13)
                c.restore()
            cy,amp,stroke=(108,12,1.8) if self.small else (450,35,5.2)
            if playing and levels and not quiet:
                for i,peak in enumerate(levels):
                    p=(i+.5)/len(levels)
                    px=x+width*p
                    ink(c,self.accent,.25+.75*p)
                    rad=.4+(peak/255)*amp
                    line(c,[(px,cy-rad),(px,cy+rad)],stroke)
            elif playing:
                for i in range(3):
                    a,b=math.sin(t*.78+i)*amp,math.cos(t*.56+i)*amp
                    ink(c,self.accent,.23+i*.18)
                    c.set_line_width(.9 if self.small else 1.8)
                    c.move_to(x,cy)
                    c.curve_to(x+width*.2,cy+a,x+width*.34,cy-b,x+width*.5,cy-a*.51)
                    c.curve_to(x+width*.68,cy+a*.24,x+width*.84,cy+b,x+width,cy)
                    c.stroke()
            if not self.small:
                movie=data.get("movie") or data.get("detail")
                if movie and movie!="Клип":
                    label(c,movie,1206,663,17,SOFT,530,align="right")
                elif data.get("codec"):
                    codec=data["codec"]
                    if data.get("rate"):
                        codec+=f"   ·   {data['rate']/1000:g} кГц"
                    label(c,codec,1206,663,16,SOFT,530,align="right")
        duration=data.get("duration")
        pos=(data.get("anchor") or 0)+(max(0,now-data.get("since",now))*1000 if playing else 0)
        ink(c,WHITE,.21)
        line(c,[(x,y),(x+width,y)],thickness)
        ink(c,self.accent)
        if duration and data.get("position") is not None:
            pos=max(0,min(duration,pos))
            end=x+width*pos/duration
            line(c,[(x,y),(end,y)],thickness)
            disc(c,end,y,thickness*1.36)
            label(c,elapsed(pos),x,y+size*1.85,size,"E8E6EC")
            label(c,elapsed(duration),x+width,y+size*1.85,size,"B9B5C1",align="right")
        else:
            label(c,"Локальный файл" if data.get("local_file") else "Bluetooth Audio",x,y+size*1.85,size,SOFT)
        c.restore()


def peaks(path,now):
    try:
        parts=path.read_bytes()[:512].split(b"\n",1)[0].split()
        if len(parts) in (7,8) and len(parts[6])==96 and 0<=now*1000-int(parts[0])<1350:
            return bytes.fromhex(parts[6].decode("ascii"))
    except (OSError,ValueError):
        pass


def state_key(data):
    return tuple(data.get(k) for k in ("title","artist","album","phone","output","playing",
                                       "control","codec","rate","cover","scene","weather","clock","pocket","local_file"))


def action(data,which):
    if not which:
        return
    if data.get("studio_track"):
        import studio
        from route import RUNTIME
        try:
            studio.send(RUNTIME/"zero-music","pause" if which=="Pause" else "play")
        except OSError:
            pass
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
    trim=getattr(ct.CDLL(None),"malloc_trim",None)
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
        from film import Panel, handoff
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
        # poll() wakes on Wayland or the decoder's one-byte frame signal.
        delay=100 if panel and panel.live else 250
        event=lib.zm_wait(max(0,min(delay,math.ceil((next_frame-time.monotonic())*1000))))
        if event<0:
            return 0 if event==-1 else 3
        if data and event>0:
            if pocket_key(data,event,statefile):
                next_frame=next_check=0
            elif event==1:
                action(data,"Pause" if data["playing"] else "Play")
        now=time.monotonic()
        if panel and panel.live and now<next_check:
            panel.pump(now)
            continue
        if now<next_frame:
            continue
        tiny=bool(data and data.get("pocket"))
        next_frame=now+(.08 if tiny else interval if data and data["playing"] and w>540 else .2)
        if now>=next_check:
            next_check=now+(.08 if tiny else .15)
            stamp=statefile.stat().st_mtime_ns
            if stamp!=last_stamp:
                data=json.loads(statefile.read_text())
                last_stamp=stamp
            if panel:
                handoff(statefile,data,panel)
                was_live=panel.live
                panel.sync(data)
                if was_live and not panel.live:
                    # Restore the entire previous artwork, even when the title
                    # and the currently cached Cairo image are unchanged.
                    previous=last_paint=None
            if panel and panel.pump(now):
                if scene:
                    scene=None
                    if trim:
                        trim(0)
                for worker in (loader.proc,status.worker):
                    if worker:
                        worker.poll()
                next_frame=next_check
                continue
            visible_art=(data.get("pocket") or {}).get("page") not in ("sources","list")
            data["cover"]=loader.poll(data,now) if visible_art and data.get("scene")!="nature" else None
            if tv:
                status.update(data,now)
            quiet=flag.exists()
            if not tv:
                data["clock"]=time.strftime("%H:%M")
            if tv and data.get("scene")=="cover" and not data.get("movie"):
                try:
                    data["detail"]=""
                    if (statefile.parent/"scene").read_text().strip()=="video":
                        from cinema import last_note
                        data["detail"]=last_note(statefile,data)
                except OSError:
                    data["detail"]=""
        key=state_key(data)
        if not scene or key!=previous:
            scene=None
            scene=Scene(data,w,h)
            if trim:
                trim(0)
            previous=key
            generation+=1
            last_paint=None
        levels=None
        if data.get("buffered") and data["playing"] and not quiet and not scene.landscape:
            levels=peaks(statefile.parent/"level",now)
        tick=int(now) if data["playing"] and data["duration"] else 0
        signature=(levels,tick,quiet,data.get("anchor",0),data.get("movie"),data.get("detail"),
                   now if data["playing"] and not levels else int(now*8) if data["playing"] and not scene.small else 0)
        if scene.menu:
            signature=("menu",generation)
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
        if full and not scene.small and all(v==generation for v in versions):
            scene.compact()
            if trim:
                trim(0)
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
        if tick_count % 3 == 0 or data.get("pocket"):
            try:
                stamp = statefile.stat().st_mtime_ns
                new = json.loads(statefile.read_text()) if stamp!=changed else data.copy()
                if tv:
                    from film import handoff
                    handoff(statefile,new,None)
                visible_art=(new.get("pocket") or {}).get("page") not in ("sources","list")
                new["cover"]=loader.poll(new,time.monotonic()) if visible_art and new.get("scene")!="nature" else None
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
            for x,y,w,h in scene.regions:
                if tick_count % 3:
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
        code={"a":2,"left":2,"d":3,"right":3,"w":4,"up":4,"s":5,"down":5,
              "m":6,"l":9,"b":10,"return":1,"space":1}.get((name or "").lower())
        if pocket_key(data,code,statefile):
            return True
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
    def blank(widget):
        cursor=Gdk.Cursor.new_for_display(widget.get_display(),Gdk.CursorType.BLANK_CURSOR)
        widget.get_window().set_cursor(cursor)
    window.connect("realize",blank)
    area.connect("realize",blank)
    window.connect("key-press-event", key)
    window.connect("destroy", Gtk.main_quit)
    window.get_screen().connect("monitors-changed", fullscreen)
    fullscreen()
    window.show_all()
    GLib.timeout_add(340 if tv else 115, tick)
    Gtk.main()
    return int(retry)


if __name__ == "__main__":
    path,tv=Path(sys.argv[1]),sys.argv[2]=="tv"
    if not os.environ.get("ZERO_UI_NICED"):
        os.nice(4)
        os.environ["ZERO_UI_NICED"]="1"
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
