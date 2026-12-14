"""Direct LCD rendering with Cairo and evdev on stock APPLaunch."""
import ctypes as C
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
KEYS={1:"ESC",14:"BACK",15:"TAB",28:"ENTER",57:"SPACE",96:"ENTER",103:"UP",108:"DOWN",105:"LEFT",106:"RIGHT",59:"F1",60:"F2",61:"F3",12:"-",13:"=",51:",",52:".",53:"/",39:";",40:"'"}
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


class App:
    def __init__(self,base,display):
        self.base,self.display=base,display
        self.running=True
        self.page=self.selected=self.source=self.result_index=0
        self.query=""
        self.search_focus="query"
        self.generation=-1
        self.state={}
        self.now={}
        self.notice="Connecting to music service"
        self.signature=None
        self.art=self.art_key=self.loader=None
        self.next_art=self.next_refresh=0
        self.connected=False

    def send(self,a,**data):
        try: studio.send(self.base,a,**data); self.notice=""
        except (OSError,ValueError): self.notice="Music service unavailable"

    def refresh(self):
        was_tv=bool(self.state.get("tv"))
        self.state=load(self.base/"studio.json")
        if bool(self.state.get("tv"))!=was_tv:
            self.change_page(2 if self.state.get("tv") else 0)
        self.now=load(self.base/"now.json")
        self.connected=(self.base/"studio.sock").is_socket()
        if self.state.get("generation",-1)!=self.generation:
            self.generation=self.state.get("generation",-1)
            self.result_index=0
            if self.state.get("results"): self.search_focus="results"
        if self.connected and self.notice=="Connecting to music service": self.notice=""
        now=time.monotonic()
        if now<self.next_art: return
        self.next_art=now+3
        d=self.now
        if not d.get("device"): self.art=self.art_key=None; return
        try:
            import covers
            if self.page!=0 or self.state.get("tv") or d.get("playing"):
                name=covers.cached_picture(d,self.loader)
            else:
                if self.loader is None: self.loader=covers.Loader(self.base/"now.json")
                name=self.loader.poll(d,now)
            key=tuple(d.get(k) for k in ("title","artist","album","local_file"))+(name,)
            if key!=self.art_key:
                self.art_key=key
                self.art=cairo.ImageSurface.create_from_png(name) if name else None
        except (OSError,ValueError,cairo.Error): self.art=None

    def paint(self):
        c=cairo.Context(self.display.surface)
        s,d=self.state,self.now
        rect(c,0,0,W,H,"11151c")
        label(c,5,13,"ZERO / "+("CONTROL DECK" if s.get("tv") else "MUSIC"),10,"79e7c7",192,True)
        output=s.get("output") or ("Ready" if self.connected else "Starting")
        if s.get("jack") is True and output=="Cardputer": output="Headphones"
        label(c,219,13,output,10,"a9b5c1",96)
        for i,n in enumerate(("Now","Search","Mix")): button(c,5+104*i,19,100,18,n,i==self.page)
        if self.page==0:
            rect(c,6,43,60,60,"252e39")
            if self.art:
                c.save(); c.rectangle(6,43,60,60); c.clip(); c.translate(6,43)
                c.scale(60/self.art.get_width(),60/self.art.get_height())
                c.set_source_surface(self.art); c.paint(); c.restore()
            else:
                color(c,"79e7c7"); c.arc(36,73,18,0,6.283); c.set_line_width(2); c.stroke()
                c.arc(36,73,4,0,6.283); c.fill()
            label(c,74,57,d.get("title") or "ZERO Music",15,"ffffff",240,True)
            label(c,74,73,d.get("artist") or "Choose a source",11,"a9b5c1",238)
            label(c,74,88,(d.get("phone") or "Studio")+(" / PLAYING" if d.get("playing") else ""),9,"79e7c7",238)
            total=d.get("duration") or 0; pos=d.get("anchor",d.get("position",0)) or 0
            if d.get("playing"): pos+=max(0,(time.monotonic()-d.get("since",time.monotonic()))*1000)
            if total: pos=min(pos,total)
            rect(c,74,96,239,3,"303a47")
            rect(c,74,96,239*min(1,max(0,pos/total)) if total else 0,3,"79e7c7")
            label(c,74,111,clock(pos)+" / "+clock(total),10,"a9b5c1")
            for i,n in enumerate(("Prev","-10","Pause" if d.get("playing") else "Play","+10","Next","Save")):
                button(c,5+i*52,120,49,22,n,self.selected==i)
        elif self.page==1:
            for i,n in enumerate(("YouTube","SC","Files","Saved","BT")): button(c,5+63*i,42,60,18,n,i==self.source)
            rect(c,5,65,310,19,"304c48" if self.search_focus=="query" else "222b35")
            label(c,10,78,self.query+(" |" if self.search_focus=="query" else "") if self.query else "Type track / artist",11,"ffffff",299)
            rows=s.get("results") or []
            start=max(0,min(self.result_index,len(rows)-3))
            if not rows: label(c,10,100,"Searching..." if s.get("busy") else "Enter to search",11,"a9b5c1")
            for i,row in enumerate(rows[start:start+3]):
                button(c,5,88+i*19,310,17,row.get("title","")+" / "+row.get("artist",""),self.search_focus=="results" and self.result_index==start+i)
        else:
            label(c,5,50,"Jack "+("ON" if s.get("jack") is True else "OFF" if s.get("jack") is False else "?")+" / HDMI "+("audio OK" if s.get("supported") else "no audio" if s.get("hdmi") else "off"),10,"79e7c7")
            for i,n in enumerate(("Auto","Cardputer","HDMI")): button(c,5+i*104,55,100,18,n,self.selected==i)
            button(c,5,78,310,19,"Volume  < "+str(s.get("volume",70))+"% >",self.selected==3)
            for i,n in enumerate(("Artwork","Video","Ambient")): button(c,5+i*104,101,100,18,n,self.selected==i+4)
            for i,n in enumerate(("Prev","Pause" if d.get("playing") else "Play","Next")): button(c,5+i*104,123,100,18,n,self.selected==i+7)
        hint="Tab: page / Enter: select" if self.page!=1 else "Left/Right: source / Down: results"
        label(c,5,159,self.notice or s.get("message") or hint,10,"a9b5c1",310)
        self.display.present()

    def change_page(self,page):
        self.page=page; self.selected=0
    def key(self,key):
        if key=="ESC":
            if self.page==1 and self.search_focus=="results": self.search_focus="query"
            elif self.page: self.change_page(0)
            else: self.running=False
            return
        if key in ("TAB","F1","F2","F3"):
            self.change_page((self.page+1)%3 if key=="TAB" else int(key[-1])-1); return
        if self.page==1:
            rows=self.state.get("results") or []
            if key in ("LEFT","RIGHT"):
                self.source=(self.source+(-1 if key=="LEFT" else 1))%5; self.search_focus="query"
            elif key=="DOWN" and rows:
                if self.search_focus=="results": self.result_index=min(len(rows)-1,self.result_index+1)
                else: self.search_focus="results"; self.result_index=0
            elif key=="UP":
                if self.result_index>0 and self.search_focus=="results": self.result_index-=1
                else: self.search_focus="query"
            elif key=="ENTER":
                if self.source==4: self.send("bluetooth"); self.change_page(0)
                elif self.search_focus=="results" and rows and not self.state.get("busy"):
                    self.send("select",index=self.result_index,generation=self.generation); self.change_page(0)
                elif not self.state.get("busy"): self.send("search",source=studio.SOURCES[self.source],query=self.query)
            elif key=="BACK": self.search_focus="query"; self.query=self.query[:-1]
            elif key=="SPACE" or len(key)==1:
                self.search_focus="query"; self.query=(self.query+(" " if key=="SPACE" else key))[:120]
            return
        if self.page==0:
            if key in ("LEFT","UP","RIGHT","DOWN"): self.selected=(self.selected+(-1 if key in ("LEFT","UP") else 1))%6
            elif key=="SPACE": self.send("toggle")
            elif key=="ENTER":
                a=("previous","seek","toggle","seek","next","favorite")[self.selected]
                self.send(a,**({"seconds":-10 if self.selected==1 else 10} if a=="seek" else {}))
            elif key in ("+","=","-"): self.send("volume",value=max(0,min(100,self.state.get("volume",70)+(5 if key!="-" else -5))))
        else:
            if self.selected==3 and key in ("LEFT","RIGHT","+","=","-"):
                self.send("volume",value=max(0,min(100,self.state.get("volume",70)+(-5 if key in ("LEFT","-") else 5))))
            elif key in ("LEFT","UP","RIGHT","DOWN"): self.selected=(self.selected+(-1 if key in ("LEFT","UP") else 1))%10
            elif key=="ENTER":
                if self.selected<3: self.send("route",mode=studio.ROUTES[self.selected])
                elif self.selected==3: self.send("volume",value=min(100,self.state.get("volume",70)+5))
                elif self.selected<7: self.send("scene",mode=studio.SCENES[self.selected-4])
                else: self.send(("previous","toggle","next")[self.selected-7])

    def run(self,keys):
        def stop(*_): self.running=False
        for sig in (signal.SIGTERM,signal.SIGINT): signal.signal(sig,stop)
        try:
            while self.running:
                events=keys.read(.10)
                for key in events: self.key(key)
                now=time.monotonic()
                if now>=self.next_refresh:
                    self.next_refresh=now+.5; self.refresh()
                signature=(self.page,self.selected,self.source,self.query,self.search_focus,self.result_index,render_key(self.page,self.state,self.now,now),self.notice,self.connected,self.art_key)
                if events or signature!=self.signature: self.paint(); self.signature=signature
        finally:
            if self.loader and self.loader.proc and self.loader.proc.poll() is None: self.loader.proc.terminate()
