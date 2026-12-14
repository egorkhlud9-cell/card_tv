"""Same compact player on Wayland or X11; no duplicate interaction model."""
import os
from pathlib import Path
import signal
import sys
import cairo
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk,Gdk,GLib
import studio_fb

class Window:
    def __init__(self,base):
        self.base=base
        self.surface=cairo.ImageSurface(cairo.FORMAT_RGB24,320,170)
        self.window=Gtk.Window(title="ZERO Music Studio")
        self.window.set_default_size(320,170)
        self.window.set_decorated(False)
        self.area=Gtk.DrawingArea()
        self.area.set_size_request(320,170)
        self.window.add(self.area)
        self.area.connect("draw",self.draw)
        self.window.connect("key-press-event",self.key)
        self.window.connect("delete-event",self.stop)
        self.app=studio_fb.App(base,self)
        self.window.show_all()
        self.window.fullscreen()
        self.app.paint()
        GLib.timeout_add(100,self.tick)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signal.SIGTERM,self.terminate)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signal.SIGINT,self.terminate)

    def present(self):
        self.area.queue_draw()

    def draw(self,widget,ctx):
        w,h=widget.get_allocated_width(),widget.get_allocated_height()
        scale=min(w/320,h/170)
        ctx.set_source_rgb(0,0,0); ctx.paint()
        ctx.translate((w-320*scale)/2,(h-170*scale)/2); ctx.scale(scale,scale)
        ctx.set_source_surface(self.surface); ctx.paint()
        return False

    def key(self,_,event):
        k=Gdk.keyval_name(event.keyval) or ""
        mapping={"Escape":"ESC","Return":"ENTER","KP_Enter":"ENTER","BackSpace":"BACK",
                 "space":"SPACE","Tab":"TAB","ISO_Left_Tab":"TAB","Up":"UP","Down":"DOWN",
                 "Left":"LEFT","Right":"RIGHT","XF86AudioRaiseVolume":"VOL_UP",
                 "XF86AudioLowerVolume":"VOL_DOWN","XF86AudioMute":"MUTE",
                 "XF86AudioPlay":"PLAY_PAUSE","XF86AudioNext":"NEXT","XF86AudioPrev":"PREVIOUS"}
        val=mapping.get(k)
        if not val:
            u=Gdk.keyval_to_unicode(event.keyval)
            val=chr(u) if u and chr(u).isprintable() else k if k in ("F1","F2","F3") else ""
        if val:
            self.app.key(val)
            if self.app.running: self.app.tick(True)
            else: self.stop()
        return True

    def tick(self):
        if not self.app.running: return False
        self.app.tick()
        return True

    def stop(self,*_):
        # Only an explicit user close marks the panel hidden. The supervisor
        # can terminate/reopen the window on HDMI hotplug without hiding it.
        (self.base/"studio-panel-hidden").touch()
        (self.base/"studio-open").unlink(missing_ok=True)
        self.terminate()
        return True

    def terminate(self,*_):
        self.app.running=False
        self.app.close()
        (self.base/"studio-panel-ready").unlink(missing_ok=True)
        if Gtk.main_level(): Gtk.main_quit()
        return False

def run(base,start=None):
    if not Gtk.init_check()[0]: raise RuntimeError("Cannot open graphics session")
    window=Window(base)
    while Gtk.events_pending(): Gtk.main_iteration_do(False)
    (base/"studio-panel-ready").write_text(str(os.getpid()))
    service=start() if start else None
    try: Gtk.main()
    finally: window.terminate()
    return service

if __name__=="__main__":
    run(Path(sys.argv[1]))
