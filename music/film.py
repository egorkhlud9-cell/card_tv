"""Decode in a separate process, present through ZERO Music's Wayland viewport."""
import ctypes as C
import os
from pathlib import Path
import sys
import time

P=C.c_void_p
I=C.c_int
S=C.c_char_p
class Param(C.Structure):
    _fields_=[("type",I),("data",P)]

class Event(C.Structure):
    _fields_=[("id",I),("error",I),("tag",C.c_uint64),("data",P)]

def bind(lib,name,result,*args):
    fn=getattr(lib,name)
    fn.argtypes=args
    fn.restype=result
    return fn


def main(args):
    os.environ["ZERO_LITE"]="1"
    ui=C.CDLL(str(Path(__file__).with_name("screen.so")))
    dims=(I*2)()
    if ui.zm_start(1,dims):
        print("Wayland unavailable",flush=True)
        return 2
    w,h=dims
    pixels=bind(ui,"zm_pixels",P,I)
    present=bind(ui,"zm_present",None,I,P,I)
    lib=C.CDLL("libmpv.so.2")
    create=bind(lib,"mpv_create",P)
    option=bind(lib,"mpv_set_option_string",I,P,S,S)
    init=bind(lib,"mpv_initialize",I,P)
    command=bind(lib,"mpv_command",I,P,C.POINTER(S))
    wait=bind(lib,"mpv_wait_event",C.POINTER(Event),P,C.c_double)
    make=bind(lib,"mpv_render_context_create",I,C.POINTER(P),P,C.POINTER(Param))
    update=bind(lib,"mpv_render_context_update",C.c_uint64,P)
    render=bind(lib,"mpv_render_context_render",I,P,C.POINTER(Param))
    free=bind(lib,"mpv_render_context_free",None,P)
    destroy=bind(lib,"mpv_terminate_destroy",None,P)
    err=bind(lib,"mpv_error_string",S,I)
    def check(code):
        if code<0:
            raise RuntimeError(err(code).decode())
    player=create()
    if not player:
        return 2
    ctx=P()
    try:
        opts=dict(config="no",vo="libmpv",audio="no",sub="no",osc="no",
                  hwdec="no",profile="sw-fast",terminal="no",ytdl="no")
        for arg in args[:-2]:
            key,_,value=arg[2:].partition("=")
            if key in ("start","end","input-ipc-server","user-agent","network-timeout",
                       "demuxer-max-bytes","demuxer-max-back-bytes","vd-lavc-threads",
                       "hr-seek","cache","cache-pause","framedrop","pause"):
                opts[key]=value or "yes"
        for key,value in opts.items():
            check(option(player,key.encode(),value.encode()))
        check(init(player))
        params=(Param*2)(Param(1,C.cast(S(b"sw"),P)),Param())
        check(make(C.byref(ctx),player,params))
        stride=C.c_size_t(w*4)
        targets=[(Param*5)(Param(17,C.addressof(dims)),Param(18,C.cast(S(b"bgr0"),P)),
                           Param(19,C.addressof(stride)),Param(20,pixels(i)),Param()) for i in range(2)]
        check(command(player,(S*3)(b"loadfile",os.fsencode(args[-1]),None)))
        loaded=pending=False
        frames=0
        start=time.monotonic()
        while True:
            if ui.zm_wait(5)<0:
                return 0
            while True:
                ev=wait(player,0).contents
                if ev.id==0:
                    break
                if ev.id==1:
                    return 0
                if ev.id==7:
                    reason=C.cast(ev.data,C.POINTER(I))[0]
                    if reason==4:
                        print("Failed to open",err(C.cast(ev.data,C.POINTER(I))[1]).decode(),flush=True)
                    return 2 if reason==4 or not frames else 0
                if ev.id==8:
                    loaded=True
            if update(ctx)&1 and loaded:
                pending=True
            if pending:
                index=ui.zm_free()
                if index>=0:
                    check(render(ctx,targets[index]))
                    present(index,None,0)
                    frames+=1
                    if frames==1:
                        print("ZERO_FRAME",w,h,round(time.monotonic()-start,2),flush=True)
                    pending=False
    finally:
        if ctx:
            free(ctx)
        destroy(player)


if __name__=="__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError,RuntimeError,AttributeError) as exc:
        print("Video renderer",str(exc)[:100],flush=True)
        sys.exit(2)
