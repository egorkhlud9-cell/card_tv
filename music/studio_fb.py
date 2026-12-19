"""Direct LCD rendering with Cairo and evdev on stock APPLaunch."""
import ctypes as C
import colorsys
import math
import sys
import fcntl
import json
import mmap
import os
import select
import signal
import struct
import time
import cairo
import studio

W,H=320,170
U=C.c_uint32

class Bits(C.Structure):
    _fields_=[("offset",U),("length",U),("msb_right",U)]
class Var(C.Structure):
    _fields_=[(n,U) for n in ("xres","yres","xres_virtual","yres_virtual","xoffset","yoffset","bits_per_pixel","grayscale")]+[(n,Bits) for n in ("red","green","blue","transp")]+[(n,U) for n in ("nonstd","activate","height","width","accel_flags","pixclock","left_margin","right_margin","upper_margin","lower_margin","hsync_len","vsync_len","sync","vmode","rotate","colorspace")]+[("reserved",U*4)]
class Fix(C.Structure):
    _fields_=[("id",C.c_char*16),("smem_start",C.c_ulong),("smem_len",U),("type",U),("type_aux",U),("visual",U),("xpanstep",C.c_uint16),("ypanstep",C.c_uint16),("ywrapstep",C.c_uint16),("line_length",U),("mmio_start",C.c_ulong),("mmio_len",U),("accel",U),("capabilities",C.c_uint16),("reserved",C.c_uint16*2)]

def ioctl(fd,code,cls):
    buf=bytearray(C.sizeof(cls))
    fcntl.ioctl(fd,code,buf,True)
    return cls.from_buffer_copy(buf)

def pixel_format(var):
    rgb=tuple((c.offset,c.length,c.msb_right) for c in (var.red,var.green,var.blue))
    if var.bits_per_pixel==16 and rgb==((11,5,0),(5,6,0),(0,5,0)): return cairo.FORMAT_RGB16_565
    if var.bits_per_pixel==32 and rgb==((16,8,0),(8,8,0),(0,8,0)): return cairo.FORMAT_RGB24
    raise RuntimeError("Unsupported LCD pixel format "+str((var.bits_per_pixel,rgb)))

def blit(target,data,w,h,bpp,src_stride,dst_stride,x=0,y=0):
    row=w*bpp
    if min(w,h,bpp)<=0 or min(x,y)<0 or src_stride<row or x*bpp+row>dst_stride or len(data)<src_stride*(h-1)+row or len(target)<(y+h-1)*dst_stride+x*bpp+row:
        raise ValueError("Invalid framebuffer geometry")
    for j in range(h):
        dst=(j+y)*dst_stride+x*bpp
        target[dst:dst+row]=data[j*src_stride:j*src_stride+row]

class Framebuffer:
    def __init__(self,path):
        self.fd=os.open(path,os.O_RDWR|os.O_CLOEXEC)
        self.mem=None
        try:
            self.var=ioctl(self.fd,0x4600,Var)
            self.fix=ioctl(self.fd,0x4602,Fix)
            if (self.var.xres,self.var.yres)!=(W,H):
                raise RuntimeError("Refusing non-LCD framebuffer: %dx%d"%(self.var.xres,self.var.yres))
            self.surface=cairo.ImageSurface(pixel_format(self.var),W,H)
            self.mem=mmap.mmap(self.fd,self.fix.smem_len,mmap.MAP_SHARED,mmap.PROT_READ|mmap.PROT_WRITE)
        except BaseException:
            self.close()
            raise
    def present(self):
        self.surface.flush()
        blit(self.mem,self.surface.get_data(),W,H,self.var.bits_per_pixel//8,self.surface.get_stride(),self.fix.line_length,self.var.xoffset,self.var.yoffset)
    def close(self):
        if self.mem is not None: self.mem.close(); self.mem=None
        if self.fd is not None: os.close(self.fd); self.fd=None
    def __enter__(self): return self
    def __exit__(self,*_): self.close()

EVENT=struct.Struct("@llHHi")
KEYS={1:"ESC",14:"BACK",15:"TAB",28:"ENTER",57:"SPACE",96:"ENTER",103:"UP",108:"DOWN",105:"LEFT",106:"RIGHT",59:"F1",60:"F2",61:"F3",114:"VOL_DOWN",115:"VOL_UP",113:"MUTE",164:"PLAY_PAUSE",163:"NEXT",165:"PREVIOUS",12:"-",13:"=",51:",",52:".",53:"/",39:";",40:"'"}
KEYS.update({i:c for i,c in enumerate("1234567890",2)})
KEYS.update({i:c for i,c in enumerate("qwertyuiop",16)})
KEYS.update({i:c for i,c in enumerate("asdfghjkl",30)})
KEYS.update({i:c for i,c in enumerate("zxcvbnm",44)})
SHIFT=dict(zip("1234567890-=,./;'","!@#$%^&*()_+<>?:\""))

class Keyboard:
    def __init__(self,path):
        self.fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC)
        self.shift=set()
        self.pending=b""
    def read(self,timeout):
        if not select.select([self.fd],[],[],timeout)[0]: return []
        try: data=os.read(self.fd,EVENT.size*64)
        except BlockingIOError: return []
        if not data: raise RuntimeError("Keyboard disconnected")
        self.pending+=data
        result=[]
        while len(self.pending)>=EVENT.size:
            _,_,kind,key,value=EVENT.unpack_from(self.pending)
            self.pending=self.pending[EVENT.size:]
            if kind!=1: continue
            if key in (42,54):
                if value: self.shift.add(key)
                else: self.shift.discard(key)
            elif value in (1,2) and key in KEYS:
                name=KEYS[key]
                if self.shift and len(name)==1: name=SHIFT.get(name,name.upper())
                result.append(name)
        return result
    def __enter__(self): return self
    def __exit__(self,*_): os.close(self.fd)

def load(path):
    try:
        d=json.loads(path.read_text())
        return d if isinstance(d,dict) else {}
    except (OSError,ValueError): return {}
def color(c,hex):
    c.set_source_rgb(*(int(hex[i:i+2],16)/255 for i in (0,2,4)))
def rect(c,x,y,w,h,col):
    color(c,col); c.rectangle(x,y,w,h); c.fill()
def label(c,x,y,s,size=10,col="e8edf5",width=300,bold=False):
    c.select_font_face("DejaVu Sans",cairo.FONT_SLANT_NORMAL,cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    c.set_font_size(size)
    s=str(s or "").replace("\n"," ")
    if c.text_extents(s).x_advance>width:
        while s and c.text_extents(s+"…").x_advance>width: s=s[:-1]
        s+="…"
    color(c,col); c.move_to(x,y); c.show_text(s)
def button(c,x,y,w,h,s,active=False):
    rect(c,x,y,w,h,"304c48" if active else "222b35")
    label(c,x+5,y+h/2+3,s,10,"79e7c7" if active else "e8edf5",w-8,active)
def clock(ms):
    sec=max(0,int(ms or 0)//1000)
    return "%d:%02d"%(sec//60,sec%60)

def render_key(page, state, data, now):
    """Metadata changes redraw immediately; media clock redraws only at 1 Hz."""
    meta=tuple(data.get(k) for k in ("device","title","artist","album","phone","playing","duration","local_file","scene"))
    if page==0:
        position=data.get("anchor",data.get("position",0)) or 0
        if data.get("playing"):
            position+=max(0,(now-data.get("since",now))*1000)
        if data.get("duration"):
            position=min(position,data["duration"])
        tick=int(position/1000)
    else:
        tick=0
    return state,meta,tick



NAV={"z":"LEFT","x":"DOWN","c":"RIGHT","f":"UP"}
MENU=("Library","Search","Scenes","Output","Queue","Track")
SOURCES=("YouTube","SoundCloud","Local files","Favorites","Bluetooth")
SCENES=("Artwork","Cinema","Landscape")
ROUTES=("Automatic","Cardputer","HDMI")

def normal_key(key,typing=False):
    if typing:
        return key
    return NAV.get(key.lower(),key) if len(key)==1 else key

def rounded(c,x,y,w,h,r=8):
    r=min(r,w/2,h/2)
    c.new_sub_path()
    for cx,cy,a in ((x+w-r,y+r,-90),(x+w-r,y+h-r,0),(x+r,y+h-r,90),(x+r,y+r,180)):
        c.arc(cx,cy,r,math.radians(a),math.radians(a+90))
    c.close_path()

def panel(c,x,y,w,h,col,r=8):
    rounded(c,x,y,w,h,r)
    color(c,col)
    c.fill()

def rgb(h):
    return tuple(int(h[i:i+2],16)/255 for i in (0,2,4))

def theme(art):
    if art is None:
        return ("101b29","090d16","b4e7a3")
    thumb=cairo.ImageSurface(cairo.FORMAT_RGB24,16,16)
    ctx=cairo.Context(thumb)
    ctx.scale(16/art.get_width(),16/art.get_height())
    ctx.set_source_surface(art); ctx.paint(); thumb.flush()
    raw=thumb.get_data()
    buckets=[0.0]*24
    for y in range(16):
        for x in range(16):
            p=y*thumb.get_stride()+x*4
            b,g,r,_=struct.unpack_from("BBBB",raw,p) if sys.byteorder=="little" else tuple(raw[p+3-i] for i in range(4))
            h,s,v=colorsys.rgb_to_hsv(r/255,g/255,b/255)
            if s>.12 and v>.12: buckets[min(23,int(h*24))]+=s*v
    hue=(max(range(24),key=buckets.__getitem__)+.5)/24 if max(buckets)>0 else .60
    def hsv(s,v): return "".join("%02x"%round(z*255) for z in colorsys.hsv_to_rgb(hue,s,v))
    return hsv(.56,.26),hsv(.50,.075),hsv(.36,.96)

def art_tile(c,art,x,y,size,accent):
    c.save(); rounded(c,x,y,size,size,9); c.clip()
    if art is not None:
        scale=max(size/art.get_width(),size/art.get_height())
        c.translate(x+(size-art.get_width()*scale)/2,y+(size-art.get_height()*scale)/2)
        c.scale(scale,scale); c.set_source_surface(art); c.paint()
    else:
        rect(c,x,y,size,size,"202b39")
        color(c,"111820"); c.arc(x+size/2,y+size/2,size*.43,0,math.tau); c.fill()
        for radius in (.18,.26,.34):
            color(c,"394653"); c.arc(x+size/2,y+size/2,size*radius,0,math.tau)
            c.set_line_width(.7); c.stroke()
        color(c,accent); c.arc(x+size/2,y+size/2,size*.105,0,math.tau); c.fill()
    c.restore()

def icon(c,name,x,y,k,col):
    c.save(); c.translate(x,y); c.scale(k,k); color(c,col)
    c.set_line_width(1.7); c.set_line_cap(cairo.LINE_CAP_ROUND); c.set_line_join(cairo.LINE_JOIN_ROUND)
    if name=="Search":
        c.arc(-2,-2,5.5,0,math.tau); c.move_to(2,2); c.line_to(7,7)
    elif name=="Library":
        for i in (-5,0,5):
            c.move_to(i,-7); c.line_to(i,6)
        c.move_to(-8,7); c.line_to(8,7)
    elif name=="Scenes":
        c.rectangle(-8,-6,16,12); c.move_to(-6,4); c.line_to(-1,-1); c.line_to(2,2); c.line_to(5,-3); c.line_to(7,4)
    elif name=="Output":
        c.move_to(-7,-3); c.line_to(-3,-3); c.line_to(2,-7); c.line_to(2,7); c.line_to(-3,3); c.line_to(-7,3); c.close_path()
        for r in (4,7): c.new_sub_path(); c.arc(2,0,r,-.8,.8)
    elif name=="Queue":
        for i in (-5,0,5):
            c.move_to(-7,i); c.line_to(6,i)
    else:
        c.move_to(-7,-6); c.line_to(7,-6); c.move_to(-7,0); c.line_to(7,0); c.move_to(-7,6); c.line_to(7,6)
        for a,b in ((-3,-6),(3,0),(-1,6)):
            c.new_sub_path(); c.arc(a,b,1.9,0,math.tau)
    c.stroke(); c.restore()

def preview(c,kind,x,y,w,h,accent,art):
    c.save(); rounded(c,x,y,w,h,6); c.clip()
    if kind==0:
        rect(c,x,y,w,h,"243340"); art_tile(c,art,x+6,y+5,h-10,accent)
        for i in range(3): rect(c,x+h+1,y+11+i*7,max(5,w-h-8-i*8),2,accent if not i else "647382")
    elif kind==1:
        rect(c,x,y,w,h,"241d35")
        for a in range(6): rect(c,x+4+a*(w-8)/6,y+4,3,3,"838099")
        color(c,accent); c.move_to(x+w*.43,y+h*.29); c.line_to(x+w*.43,y+h*.75); c.line_to(x+w*.66,y+h*.52); c.close_path(); c.fill()
        rect(c,x+7,y+h-5,w-14,2,"77728b")
    else:
        g=cairo.LinearGradient(x,y,x,y+h); g.add_color_stop_rgb(0,.12,.19,.38); g.add_color_stop_rgb(1,.70,.38,.28)
        c.set_source(g); c.paint()
        color(c,"e5c4a0"); c.arc(x+w*.70,y+h*.30,6,0,math.tau); c.fill()
        for col,points in (("31465a",((0,1),(.26,.26),(.5,.8),(.73,.38),(1,1))),("192e3d",((0,1),(.15,.55),(.39,.84),(.62,.54),(1,1)))):
            color(c,col)
            for i,(px,py) in enumerate(points):
                (c.move_to if i==0 else c.line_to)(x+w*px,y+h*py)
            c.close_path(); c.fill()
    c.restore()

class App:
    def __init__(self,base,display):
        self.base,self.display=base,display
        self.running=True
        self.page="now"
        self.selected=0
        self.source=0
        self.query=""
        self.search_focus="query"
        self.result_index=0
        self.generation=-1
        self.state={}
        self.now={}
        self.notice="Connecting to music service"
        self.signature=None
        self.art=self.art_key=self.loader=None
        self.palette=theme(None)
        self.next_art=self.next_refresh=0
        self.connected=False
        self.volume_pending=None
        self.volume_until=0
        self.notice_until=0
        self.return_page="sources"
        self.origin=None
        self.theme_key=None

    def send(self,a,**data):
        try:
            studio.send(self.base,a,**data)
            self.notice=""
        except (OSError,ValueError):
            self.notice="Music service unavailable"

    def volume(self,step):
        v=self.volume_pending if self.volume_pending is not None else self.state.get("volume",70)
        v=max(0,min(100,v+step))
        self.volume_pending=v
        self.volume_until=time.monotonic()+2
        self.send("volume",value=v)

    def refresh(self):
        self.state=load(self.base/"studio.json")
        self.now=load(self.base/"now.json")
        self.connected=(self.base/"studio.sock").is_socket()
        if self.connected and self.notice=="Connecting to music service": self.notice=""
        generation=self.state.get("generation",-1)
        if generation!=self.generation:
            self.generation=generation
            if self.page=="search" and self.search_focus=="waiting":
                self.search_focus="results" if self.state.get("results") else "query"
                self.result_index=0
        if self.search_focus=="waiting" and not self.state.get("busy") and time.monotonic()>self.notice_until:
            self.search_focus="query"
        if self.volume_pending is not None and (self.state.get("volume")==self.volume_pending or time.monotonic()>=self.volume_until):
            self.volume_pending=None
        now=time.monotonic()
        if now<self.next_art: return
        self.next_art=now+3
        d=self.now
        if not d.get("device"):
            self.art=self.art_key=None; self.palette=theme(None); return
        try:
            import covers
            # One LCD loader, no duplicate HTTP/decode jobs when HDMI owns artwork.
            if self.state.get("tv"):
                name=covers.cached_picture(d,self.loader)
            else:
                if self.loader is None: self.loader=covers.Loader(self.base/"now.json")
                name=self.loader.poll(d,now)
            key=tuple(d.get(k) for k in ("title","artist","album","local_file"))+(name,)
            if key!=self.art_key:
                self.art_key=key
                self.art=cairo.ImageSurface.create_from_png(name) if name else None
                self.palette=theme(self.art)
        except (OSError,ValueError,cairo.Error):
            self.art=None; self.palette=theme(None)

    def change_page(self,page):
        self.page=page
        self.selected=0
        if page=="menu": self.selected=1
        if page=="search": self.search_focus="query"

    def open_source(self):
        self.source=self.selected
        if self.source==4:
            self.send("bluetooth"); self.change_page("now"); return
        self.query=""
        self.result_index=0
        self.change_page("search")
        if self.source>=2: self.search()

    def search(self):
        self.search_focus="waiting"
        self.notice_until=time.monotonic()+2
        self.send("search",source=studio.SOURCES[self.source],query=self.query)
        if self.notice: self.search_focus="query"

    def select_menu(self):
        item=MENU[self.selected]
        self.change_page({"Library":"sources","Search":"search","Scenes":"scenes",
                          "Output":"output","Queue":"queue","Track":"track"}[item])
        if item=="Search":
            if self.source>=2: self.source=0
            self.query=""
        if item=="Output": self.selected=studio.ROUTES.index(self.state.get("mode")) if self.state.get("mode") in studio.ROUTES else 0
        if item=="Scenes": self.selected=studio.SCENES.index(self.now.get("scene")) if self.now.get("scene") in studio.SCENES else 0
        if item=="Queue": self.selected=max(0,self.state.get("index",0))

    def key(self,key):
        typing=self.page=="search" and self.search_focus=="query"
        key=normal_key(key,typing)
        if key in ("VOL_UP","VOL_DOWN","PLAY_PAUSE","NEXT","PREVIOUS","MUTE"):
            if key in ("VOL_UP","VOL_DOWN","MUTE"):
                self.volume(5 if key=="VOL_UP" else -5 if key=="VOL_DOWN" else -100)
            else: self.send({"PLAY_PAUSE":"toggle","NEXT":"next","PREVIOUS":"previous"}[key])
            return
        if key=="ESC":
            if self.page=="now": self.running=False
            elif self.page=="menu": self.change_page("now")
            elif self.page=="search" and self.search_focus!="query": self.search_focus="query"
            else: self.change_page("menu")
            return
        if not typing:
            if key in ("s","S","-","d","D","+","="):
                self.volume(-5 if key.lower() in ("s","-") else 5); return
            if key=="SPACE":
                self.send("toggle"); return
        if self.page=="now":
            if key in ("ENTER","TAB"): self.change_page("menu")
            elif key in ("LEFT","RIGHT"): self.send("previous" if key=="LEFT" else "next")
            elif key in ("UP","DOWN"): self.volume(5 if key=="UP" else -5)
            elif key=="F2": self.change_page("search")
            return
        if self.page=="menu":
            if key=="ENTER": self.select_menu()
            elif key in ("LEFT","UP","RIGHT","DOWN"):
                self.selected=(self.selected+(-1 if key in ("LEFT","UP") else 1))%len(MENU)
            elif key=="TAB": self.change_page("now")
            return
        if self.page=="search":
            if typing:
                if key=="ENTER": self.search()
                elif key=="BACK": self.query=self.query[:-1]
                elif key=="TAB":
                    self.change_page("sources")
                elif key in ("LEFT","RIGHT"):
                    self.source=(self.source+(-1 if key=="LEFT" else 1))%4
                elif key=="DOWN" and self.state.get("results"): self.search_focus="results"
                elif key=="SPACE" or len(key)==1:
                    self.query=(self.query+(" " if key=="SPACE" else key))[:120]
            elif self.search_focus=="results":
                rows=self.state.get("results") or []
                if key in ("UP","DOWN"):
                    self.result_index=max(0,min(len(rows)-1,self.result_index+(-1 if key=="UP" else 1)))
                elif key in ("LEFT","TAB","BACK"): self.search_focus="query"
                elif key=="ENTER" and rows and not self.state.get("busy"):
                    self.send("select",index=self.result_index,generation=self.generation); self.change_page("now")
            return
        rows=self.state.get("queue") or []
        limit={"sources":5,"scenes":3,"output":3,"track":5,"queue":len(rows)}[self.page]
        if key in ("UP","DOWN","LEFT","RIGHT") and limit:
            self.selected=(self.selected+(-1 if key in ("UP","LEFT") else 1))%limit
        elif key=="ENTER" and limit:
            if self.page=="sources": self.open_source()
            elif self.page=="scenes":
                if self.selected==1 and not self.state.get("tv"):
                    self.notice="Cinema requires HDMI in this build"
                else:
                    self.send("scene",mode=studio.SCENES[self.selected]); self.change_page("now")
            elif self.page=="output":
                self.send("route",mode=studio.ROUTES[self.selected]); self.change_page("now")
            elif self.page=="queue":
                self.send("queue-select",index=self.selected); self.change_page("now")
            else:
                a=("favorite","seek","seek","previous","next")[self.selected]
                self.send(a,**({"seconds":-10 if self.selected==1 else 10} if a=="seek" else {})); self.change_page("now")

    def header(self,c,title):
        bg,dark,accent=self.palette
        label(c,12,17,title,10,accent,205,True)
        source=self.state.get("output") or ("Ready" if self.connected else "Starting")
        if self.state.get("jack") is True and source=="Cardputer": source="Jack"
        label(c,242,17,source,9,"e6edf7",68)
        rect(c,12,24,296,1,"35414b")

    def footer(self,c,txt):
        panel(c,8,145,304,20,"101720",6)
        label(c,14,158,txt,9,"d1dce5",292)

    def list_view(self,c,rows,index,top=30,height=110):
        accent=self.palette[-1]
        if not rows:
            label(c,14,67,"Nothing here yet",15,"dce7f0",290,True)
            label(c,14,88,"Choose a source or search a track",10,"b3c2d3",290)
            return
        n=max(1,height//25)
        start=max(0,min(index,len(rows)-n))
        for i,row in enumerate(rows[start:start+n]):
            title,sub=row
            active=start+i==index
            panel(c,10,top+i*25,300,23,accent if active else "1b2633",5)
            label(c,17,top+i*25+15,title,12,"111b24" if active else "f1f5fa",190,active)
            label(c,213,top+i*25+15,sub,9,"233443" if active else "9caebb",90)

    def paint(self):
        c=cairo.Context(self.display.surface)
        s,d=self.state,self.now
        bg,dark,accent=self.palette
        g=cairo.LinearGradient(0,0,320,170); g.add_color_stop_rgb(0,*rgb(bg)); g.add_color_stop_rgb(1,*rgb(dark))
        c.set_source(g); c.paint()
        title={"now":"ZERO / "+("HDMI DECK" if s.get("tv") else "MUSIC"),
               "menu":"QUICK MENU","sources":"MUSIC LIBRARY","search":"SEARCH",
               "scenes":"VISUAL MODES","output":"AUDIO OUTPUT","queue":"PLAY QUEUE","track":"TRACK ACTIONS"}[self.page]
        self.header(c,title)
        if self.page=="now" and not s.get("tv") and d.get("scene")=="nature":
            preview(c,2,8,29,304,112,accent,self.art)
            shade=cairo.LinearGradient(0,65,0,141)
            shade.add_color_stop_rgba(0,0,0,0,0)
            shade.add_color_stop_rgba(1,0,0,0,.92)
            c.save(); rounded(c,8,29,304,112,6); c.clip()
            c.set_source(shade); c.paint(); c.restore()
            label(c,16,48,time.strftime("%H:%M"),19,"ffffff",100,True)
            label(c,16,112,d.get("title") or "Ambient",17,"ffffff",286,True)
            label(c,16,130,d.get("artist") or "Choose a source",10,"d1dce5",286)
            self.footer(c,"Z/C  Track    F/X  Volume    Enter  Menu")
        elif self.page=="now":
            art_tile(c,self.art,12,32,93,accent)
            label(c,116,43,("HDMI · "+d.get("scene","cover").upper()) if s.get("tv") else (d.get("phone") or "Choose a source"),9,accent,190,True)
            label(c,116,66,d.get("title") or "ZERO Music",18,"ffffff",190,True)
            label(c,116,82,d.get("artist") or "Press Enter to begin",10,"d1dce5",190)
            label(c,116,94,"PLAYING" if d.get("playing") else "PAUSED" if d.get("device") else "READY",9,accent)
            total=d.get("duration") or 0
            pos=d.get("anchor",d.get("position",0)) or 0
            if d.get("playing"): pos+=max(0,(time.monotonic()-d.get("since",time.monotonic()))*1000)
            if total: pos=min(total,pos)
            panel(c,116,101,192,3,"394653",1)
            if total and pos>0: panel(c,116,101,max(1,192*min(1,pos/total)),3,accent,1)
            label(c,116,117,clock(pos),9,"c9d7e3")
            label(c,270,117,clock(total),9,"c9d7e3",38)
            v=self.volume_pending if self.volume_pending is not None else s.get("volume",70)
            label(c,13,137,"VOL",9,"afbdcb")
            panel(c,38,131,70,4,"394653",2)
            if v: panel(c,38,131,max(1,70*v/100),4,accent,2)
            label(c,116,137,str(v)+"%",9,accent)
            label(c,204,137,"Space: "+("Pause" if d.get("playing") else "Play"),9,"e3edf6",104)
            self.footer(c,"Z/C  Track    F/X  Volume    Enter  Menu")
        elif self.page=="menu":
            # 6-icon radial ring, no costly animated effects.
            for i,name in enumerate(MENU):
                a=-math.pi/2+i*math.tau/6
                x=160+math.cos(a)*76; y=83+math.sin(a)*41
                active=i==self.selected
                panel(c,x-27,y-16,54,32,accent if active else "1c2834",8)
                icon(c,name,x,y-3,.9,"16232c" if active else "cadbe9")
                label(c,x-24,y+12,name,8,"16232c" if active else "b9c9d7",49,active)
            color(c,accent); c.arc(160,83,12,0,math.tau); c.set_line_width(1); c.stroke()
            label(c,153,86,"OK",8,accent)
            self.footer(c,"F/Z  Previous   X/C  Next   Enter  Open")
        elif self.page=="sources":
            self.list_view(c,[(n,("Online","Online","Offline","Saved","Phone")[i]) for i,n in enumerate(SOURCES)],self.selected)
            self.footer(c,"F/X  Move     Enter  Open     Esc  Back")
        elif self.page=="scenes":
            for i,n in enumerate(SCENES):
                x=10+i*101
                panel(c,x,34,98,93,accent if i==self.selected else "1b2633",7)
                preview(c,i,x+4,38,90,54,accent,self.art)
                label(c,x+7,107,n,11,"111b24" if i==self.selected else "e5edf5",84,True)
                label(c,x+7,120,("Album","Music video","Ambient")[i],9,"34434a" if i==self.selected else "a4b5c5",84)
            self.footer(c,"Z/C Choose · Enter Apply" if s.get("hdmi") else "Cinema requires HDMI · Other modes local")
        elif self.page=="output":
            self.list_view(c,[(n,("Jack first","Local / Jack","Display audio")[i]) for i,n in enumerate(ROUTES)],self.selected)
            label(c,13,126,"HDMI "+("audio OK" if s.get("supported") else "no audio")+
                  "   /   Jack "+("ON" if s.get("jack") is True else "OFF" if s.get("jack") is False else "?"),10,accent,290)
            self.footer(c,"F/X  Choose    Enter  Apply    Esc  Back")
        elif self.page=="search":
            panel(c,10,29,300,24,"253342" if self.search_focus=="query" else "192532",5)
            label(c,16,45,self.query+(" |" if self.search_focus=="query" else "") if self.query else "Type artist or song",12,"fffefe",225)
            label(c,239,45,SOURCES[self.source],9,accent,65)
            if self.search_focus=="waiting":
                label(c,15,85,"Searching…",16,accent,285,True)
            elif self.search_focus=="results":
                self.list_view(c,[(r.get("title",""),r.get("artist","")) for r in s.get("results",[])],self.result_index,57,79)
            else:
                label(c,14,77,"All letters work normally here.",11,"d9e3eb",292)
                label(c,14,96,"Enter searches. Tab changes source.",10,"a9bacc",292)
                if s.get("message"): label(c,14,118,s["message"],10,accent,292)
            self.footer(c,"Type freely   Enter  Search / Play   Esc  Back")
        elif self.page=="queue":
            self.list_view(c,[(r.get("title",""),r.get("artist","")) for r in s.get("queue",[])],self.selected)
            self.footer(c,"F/X  Move     Enter  Play     Esc  Back")
        else:
            self.list_view(c,[(n,"") for n in ("Save / remove favorite","Seek -10 s","Seek +10 s","Previous track","Next track")],self.selected)
            self.footer(c,"F/X  Move     Enter  Apply     Esc  Back")
        if self.notice and self.notice!="Connecting to music service":
            self.footer(c,self.notice)
        self.display.present()

    def tick(self,force=False):
        now=time.monotonic()
        if now>=self.next_refresh:
            self.next_refresh=now+.5; self.refresh()
        signature=(self.page,self.selected,self.source,self.query,self.search_focus,self.result_index,
                   render_key(0 if self.page=="now" else 1,self.state,self.now,now),
                   self.notice,self.connected,self.art_key,self.volume_pending)
        if force or signature!=self.signature:
            self.paint(); self.signature=signature

    def close(self):
        if self.loader and self.loader.proc and self.loader.proc.poll() is None:
            self.loader.proc.terminate()
            try: self.loader.proc.wait(.2)
            except Exception:
                self.loader.proc.kill(); self.loader.proc.wait()

    def run(self,keys):
        def stop(*_): self.running=False
        for sig in (signal.SIGTERM,signal.SIGINT): signal.signal(sig,stop)
        try:
            while self.running:
                events=keys.read(.10)
                for key in events: self.key(key)
                if self.running: self.tick(bool(events))
        finally: self.close()
