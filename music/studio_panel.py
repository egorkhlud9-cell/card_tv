#!/usr/bin/python3
"""Compact keyboard-first player / HDMI control deck. No audio decoding here."""
import json
from pathlib import Path
import sys
import time
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk, Gdk, GLib, Pango, GdkPixbuf
import covers
import studio

CSS = b"""
* { font-family: DejaVu Sans; font-size: 10px; }
window, box, stack, viewport, scrolledwindow, list { background-color: #11151c; color: #e8edf5; }
label { color: #e8edf5; }
.title { font-size: 15px; font-weight: bold; color: #ffffff; }
.subtle { color: #9daaba; }
.accent { color: #79e7c7; font-weight: bold; }
button, entry { min-height: 16px; min-width: 12px; padding: 1px 5px;
  margin: 0; border: 1px solid #303a47; border-radius: 4px; background: #222b35; color: #e8edf5; }
button:focus, entry:focus, row:focus { border-color: #79e7c7; outline: 1px solid #79e7c7; outline-offset: -1px; }
button:hover, button:checked, row:selected { background: #304c48; color: #ffffff; }
row { padding: 2px 3px; border-bottom: 1px solid #28313c; }
entry { padding: 2px 4px; }
progressbar, progressbar trough, progressbar progress { min-height: 4px; }
progressbar trough, scale trough { background: #303a47; border-radius: 4px; }
progressbar progress, scale highlight { background: #79e7c7; border-radius: 4px; }
scale { min-height: 16px; padding: 1px 4px; }
scale slider { min-width: 10px; min-height: 10px; margin: -4px; background: #79e7c7; }
"""


def load(path):
    try:
        data=json.loads(path.read_text())
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):
        return {}


def label(text="",cls="",size=28):
    w=Gtk.Label(label=text)
    w.set_xalign(0)
    w.set_ellipsize(Pango.EllipsizeMode.END)
    w.set_max_width_chars(size)
    if cls:
        w.get_style_context().add_class(cls)
    return w


def text(widget,value):
    value=str(value or "")
    if widget.get_text()!=value:
        widget.set_text(value)


def clock(ms):
    sec=max(0,int(ms or 0)//1000)
    return "%d:%02d"%(sec//60,sec%60)


class App:
    def __init__(self, base, deck, foreground=False):
        self.base,self.deck=base,deck
        self.foreground=foreground
        self.state={}
        self.now={}
        self.generation=-1
        self.source="youtube"
        self.art=None
        self.next_art=0
        self.loader=covers.Loader(base/"now.json")
        self.volume_pending=None
        self.updating=False
        self.timeout_id=0
        self.window=Gtk.Window(title="ZERO Music Studio")
        self.window.set_default_size(320,170)
        self.window.set_decorated(False)
        self.window.connect("delete-event",self.close)
        self.window.connect("key-press-event",self.key)
        root=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=2)
        root.set_border_width(4)
        self.window.add(root)
        header=Gtk.Box(spacing=3)
        brand=label("ZERO / "+("CONTROL DECK" if deck else "MUSIC"),"accent")
        self.brand=brand
        self.route_label=label("","subtle",20)
        self.route_label.set_xalign(1)
        header.pack_start(brand,True,True,0)
        header.pack_end(self.route_label,False,False,0)
        root.pack_start(header,False,False,0)
        self.stack=Gtk.Stack()
        self.stack.set_homogeneous(False)
        nav=Gtk.Box(spacing=3)
        self.tabs={}
        for name,caption in (("now","Now"),("search","Search"),("mix","Mix")):
            button=self.button(caption,lambda n=name:self.page(n))
            self.tabs[name]=button
            nav.pack_start(button,True,True,0)
        nav.pack_end(self.button("×",lambda:self.close()),False,False,0)
        root.pack_start(nav,False,False,0)
        self.stack.add_named(self.now_page(),"now")
        self.stack.add_named(self.search_page(),"search")
        self.stack.add_named(self.mix_page(),"mix")
        root.pack_start(self.stack,True,True,0)
        self.notice=label("Starting player…","subtle",50)
        root.pack_end(self.notice,False,False,0)
        css=Gtk.CssProvider()
        css.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(self.window.get_screen(),css,
                                               Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.window.show_all()
        self.page("mix" if deck else "now")
        self.fullscreen()
        self.window.get_screen().connect("monitors-changed",lambda *_:self.fullscreen())
        self.refresh()
        import os
        studio.atomic(base/"studio-panel-ready",str(os.getpid()))
        GLib.timeout_add(750,self.refresh)

    def send(self,action,**kw):
        try:
            studio.send(self.base,action,**kw)
        except (OSError,ValueError):
            text(self.notice,"Receiver unavailable")

    def button(self,caption,fn):
        b=Gtk.Button(label=caption)
        b.connect("clicked",lambda *_:fn())
        return b

    def row(self,*buttons):
        box=Gtk.Box(spacing=3)
        for button in buttons:
            box.pack_start(button,True,True,0)
        return box

    def now_page(self):
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        info=Gtk.Box(spacing=7)
        self.image=Gtk.Image()
        self.image.set_size_request(50,50)
        self.image.set_from_icon_name("audio-x-generic",Gtk.IconSize.DIALOG)
        info.pack_start(self.image,False,False,0)
        meta=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=1)
        self.title=label("ZERO Music","title",24)
        self.artist=label("Choose a source","subtle",30)
        self.track_source=label("","accent",30)
        for w in (self.title,self.artist,self.track_source):
            meta.pack_start(w,False,False,0)
        info.pack_start(meta,True,True,0)
        box.pack_start(info,False,False,0)
        progress=Gtk.Box(spacing=4)
        self.elapsed=label("0:00","subtle",6)
        self.progress=Gtk.ProgressBar()
        self.duration=label("0:00","subtle",6)
        progress.pack_start(self.elapsed,False,False,0)
        progress.pack_start(self.progress,True,True,0)
        progress.pack_end(self.duration,False,False,0)
        box.pack_start(progress,False,False,0)
        self.play=self.button("Play",lambda:self.send("toggle"))
        self.favorite=self.button("Save",lambda:self.send("favorite"))
        self.prev=self.button("Prev",lambda:self.send("previous"))
        self.next=self.button("Next",lambda:self.send("next"))
        self.back10=self.button("-10",lambda:self.send("seek",seconds=-10))
        self.fwd10=self.button("+10",lambda:self.send("seek",seconds=10))
        box.pack_start(self.row(self.prev,self.back10,self.play,self.fwd10,self.next,self.favorite),False,False,0)
        return box

    def search_page(self):
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        providers=Gtk.Box(spacing=3)
        self.providers={}
        for key,caption in (("youtube","YouTube"),("soundcloud","SC"),("files","Files"),("saved","Saved")):
            b=self.button(caption,lambda source=key:self.provider(source))
            self.providers[key]=b
            providers.pack_start(b,True,True,0)
        providers.pack_end(self.button("BT",lambda:(self.send("bluetooth"),self.page("now"))),True,True,0)
        box.pack_start(providers,False,False,0)
        line=Gtk.Box(spacing=3)
        self.entry=Gtk.Entry()
        self.entry.set_placeholder_text("Track / artist")
        self.entry.set_max_length(120)
        self.entry.connect("activate",lambda *_:self.search())
        self.entry.connect("key-press-event",self.entry_key)
        line.pack_start(self.entry,True,True,0)
        line.pack_end(self.button("Go",self.search),False,False,0)
        box.pack_start(line,False,False,0)
        self.results=Gtk.ListBox()
        self.results.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.results.set_activate_on_single_click(False)
        self.results.connect("row-activated",self.selected)
        scroll=Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.results)
        box.pack_start(scroll,True,True,0)
        return box

    def mix_page(self):
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        self.audio_info=label("AUDIO OUTPUT","accent",45)
        box.pack_start(self.audio_info,False,False,0)
        self.routes={}
        line=Gtk.Box(spacing=3)
        for mode,caption in (("auto","Auto"),("local","Cardputer"),("hdmi","HDMI")):
            b=self.button(caption,lambda m=mode:self.send("route",mode=m))
            self.routes[mode]=b
            line.pack_start(b,True,True,0)
        box.pack_start(line,False,False,0)
        volume=Gtk.Box(spacing=4)
        volume.pack_start(label("Volume","subtle"),False,False,0)
        self.volume=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,0,100,5)
        self.volume.set_draw_value(False)
        self.volume.connect("value-changed",self.change_volume)
        volume.pack_start(self.volume,True,True,0)
        self.volume_text=label("70%","accent",5)
        volume.pack_end(self.volume_text,False,False,0)
        box.pack_start(volume,False,False,0)
        self.scene_buttons={}
        scene_row=Gtk.Box(spacing=3)
        for mode,caption in (("cover","Artwork"),("video","Video"),("nature","Ambient")):
            b=self.button(caption,lambda m=mode:self.send("scene",mode=m))
            self.scene_buttons[mode]=b
            scene_row.pack_start(b,True,True,0)
        box.pack_start(scene_row,False,False,0)
        self.mix_play=self.button("Play",lambda:self.send("toggle"))
        self.mix_prev=self.button("Prev",lambda:self.send("previous"))
        self.mix_next=self.button("Next",lambda:self.send("next"))
        box.pack_start(self.row(self.mix_prev,self.mix_play,self.mix_next),False,False,0)
        return box

    def fullscreen(self):
        screen=self.window.get_screen()
        display=self.window.get_display()
        sizes=[]
        for i in range(display.get_n_monitors()):
            geo=display.get_monitor(i).get_geometry()
            sizes.append((geo.width*geo.height,i))
        if sizes:
            self.window.fullscreen_on_monitor(screen,min(sizes)[1])
        else:
            self.window.fullscreen()

    def page(self,name):
        self.stack.set_visible_child_name(name)
        for key,w in self.tabs.items():
            w.set_relief(Gtk.ReliefStyle.NORMAL if key==name else Gtk.ReliefStyle.NONE)
        if name=="search":
            self.entry.grab_focus()
        else:
            self.tabs[name].grab_focus()

    def provider(self,source):
        self.source=source
        for key,w in self.providers.items():
            w.set_relief(Gtk.ReliefStyle.NORMAL if key==source else Gtk.ReliefStyle.NONE)
        if source in ("files","saved"):
            self.search()
        else:
            self.entry.grab_focus()

    def search(self):
        if self.state.get("busy"):
            text(self.notice,"Wait for the current request")
            return
        self.send("search",source=self.source,query=self.entry.get_text())

    def entry_key(self,widget,event):
        if event.keyval==Gdk.KEY_Down:
            row=self.results.get_row_at_index(0)
            if row:
                self.results.select_row(row)
                row.grab_focus()
                return True
        return False

    def selected(self,_,row):
        if not self.state.get("busy"):
            self.send("select",index=row.get_index(),generation=self.generation)
            self.page("now")

    def change_volume(self,scale):
        if self.updating:
            return
        self.volume_pending=int(scale.get_value())
        text(self.volume_text,str(self.volume_pending)+"%")
        if self.timeout_id:
            GLib.source_remove(self.timeout_id)
        self.timeout_id=GLib.timeout_add(150,self.flush_volume)

    def flush_volume(self):
        self.timeout_id=0
        if self.volume_pending is not None:
            self.send("volume",value=self.volume_pending)
            self.volume_pending=None
        return False

    def artwork(self,data,now):
        if now<self.next_art:
            return
        self.next_art=now+3
        picture=None
        try:
            if data.get("title") and data.get("device"):
                if self.deck or data.get("playing") or self.stack.get_visible_child_name()!="now":
                    picture=covers.cached_picture(data,self.loader)
                else:
                    picture=self.loader.poll(data,now)
            if picture!=self.art:
                self.art=picture
                if picture:
                    self.image.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(picture,50,50,True))
                else:
                    self.image.set_from_icon_name("audio-x-generic",Gtk.IconSize.DIALOG)
        except (OSError,ValueError,GLib.Error):
            self.art=None
            self.image.set_from_icon_name("audio-x-generic",Gtk.IconSize.DIALOG)

    def refresh(self):
        self.state=load(self.base/"studio.json")
        self.now=load(self.base/"now.json")
        s,d=self.state,self.now
        if self.foreground and "tv" in s and bool(s["tv"])!=self.deck:
            self.deck=bool(s["tv"])
            text(self.brand,"ZERO / "+("CONTROL DECK" if self.deck else "MUSIC"))
            self.page("mix" if self.deck else "now")
        current=time.monotonic()
        jack=s.get("jack")
        output=s.get("output") or "No audio"
        if jack is True and output=="Cardputer":
            output="Headphones"
        text(self.route_label,output)
        text(self.title,d.get("title") or "ZERO Music")
        text(self.artist,d.get("artist") or "Choose a source")
        text(self.track_source,(d.get("phone") or "Studio")+("  /  PLAYING" if d.get("playing") else ""))
        position=d.get("anchor",d.get("position",0)) or 0
        if d.get("playing"):
            position+=max(0,(current-d.get("since",current))*1000)
        total=d.get("duration") or 0
        if total:
            position=min(position,total)
        self.progress.set_fraction(max(0,min(1,position/total)) if total else 0)
        text(self.elapsed,clock(position))
        text(self.duration,clock(total))
        self.play.set_label("Pause" if d.get("playing") else "Play")
        own=bool(d.get("studio_track"))
        self.favorite.set_sensitive(own)
        self.favorite.set_label("Saved" if s.get("favorite") else "Save")
        self.back10.set_sensitive(own)
        self.fwd10.set_sensitive(own)
        self.prev.set_sensitive(bool(d.get("control")) or own and s.get("index",0)>0)
        self.next.set_sensitive(bool(d.get("control")) or own and s.get("index",0)+1<s.get("count",0))
        self.play.set_sensitive(bool(d.get("control")) or own)
        self.artwork(d,current)
        message=s.get("message") or ("HDMI + internal deck" if self.deck else "Tab / Enter · Esc closes")
        text(self.notice,message)
        text(self.audio_info,("Jack ON" if jack is True else "Jack ?" if jack is None else "Jack OFF")+
             "  /  HDMI "+("audio OK" if s.get("supported") else "no audio / unknown" if s.get("hdmi") else "off"))
        self.mix_play.set_label(self.play.get_label())
        self.mix_play.set_sensitive(self.play.get_sensitive())
        self.mix_prev.set_sensitive(self.prev.get_sensitive())
        self.mix_next.set_sensitive(self.next.get_sensitive())
        for mode,b in self.routes.items():
            b.set_relief(Gtk.ReliefStyle.NORMAL if mode==s.get("mode") else Gtk.ReliefStyle.NONE)
        for mode,b in self.scene_buttons.items():
            b.set_sensitive(bool(s.get("tv")))
            b.set_relief(Gtk.ReliefStyle.NORMAL if mode==d.get("scene") else Gtk.ReliefStyle.NONE)
        self.volume.set_sensitive(bool(s.get("output")))
        if self.volume_pending is None:
            self.updating=True
            try:
                self.volume.set_value(s.get("volume",70))
                text(self.volume_text,str(s.get("volume",70))+"%")
            finally:
                self.updating=False
        generation=s.get("generation",-1)
        if generation!=self.generation:
            self.generation=generation
            for row in self.results.get_children():
                self.results.remove(row)
            for track in s.get("results",[]):
                row=Gtk.ListBoxRow()
                name=track.get("title","")
                artist=track.get("artist","")
                row.add(label(name+(" · "+artist if artist else ""),size=40))
                self.results.add(row)
            self.results.show_all()
        return True

    def key(self,_,event):
        k=event.keyval
        if k==Gdk.KEY_Escape:
            self.close()
            return True
        for key,page in ((Gdk.KEY_F1,"now"),(Gdk.KEY_F2,"search"),(Gdk.KEY_F3,"mix")):
            if k==key:
                self.page(page)
                return True
        if isinstance(self.window.get_focus(),Gtk.Entry):
            return False
        if k in (Gdk.KEY_plus,Gdk.KEY_equal,Gdk.KEY_minus):
            self.send("volume",value=max(0,min(100,self.state.get("volume",70)+(5 if k!=Gdk.KEY_minus else -5))))
            return True
        if self.stack.get_visible_child_name()=="now":
            if k in (Gdk.KEY_Left,Gdk.KEY_Right) and self.now.get("studio_track"):
                self.send("seek",seconds=-10 if k==Gdk.KEY_Left else 10)
                return True
            if k==Gdk.KEY_n:
                self.send("next")
                return True
            if k==Gdk.KEY_p:
                self.send("previous")
                return True
        return False

    def close(self,*_):
        (self.base/"studio-panel-hidden").touch()
        (self.base/"studio-open").unlink(missing_ok=True)
        (self.base/"studio-panel-ready").unlink(missing_ok=True)
        self.send("close")
        if self.loader.proc and self.loader.proc.poll() is None:
            self.loader.proc.terminate()
        Gtk.main_quit()
        return True

    def terminate(self):
        if self.loader.proc and self.loader.proc.poll() is None:
            self.loader.proc.terminate()
            try:
                self.loader.proc.wait(.3)
            except Exception:
                self.loader.proc.kill()
                self.loader.proc.wait()
        Gtk.main_quit()
        return False


if __name__=="__main__":
    import signal
    app=App(Path(sys.argv[1]),sys.argv[2]=="deck")
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signal.SIGTERM,app.terminate)
    Gtk.main()
