/* Minimal Wayland shm presenter. Cairo draws directly into one of two buffers.
 * Only the meter and clock rectangles change on a steady track. */
#define _GNU_SOURCE
#include <errno.h>
#include <limits.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>
#include "frames.h"
#include "xdg-shell-client-protocol.h"
#include "viewporter-client-protocol.h"

struct monitor {
    struct wl_output *out;
    uint32_t id;
    int w,h,scale;
    char name[64];
};
struct slot { struct wl_buffer *buffer; void *pixels; int busy; };
static struct wl_display *display;
static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct xdg_wm_base *wm;
static struct wp_viewporter *porter;
static struct wl_surface *surface;
static struct wl_seat *seat;
static struct wl_keyboard *kbd;
static struct wl_pointer *pointer;
static struct monitor monitors[12], *monitor;
static int video_active;
static int nmon, width,height,fw,fh,sw,sh, configured, closed, event;
static double px,py;
static struct slot slots[2];

static void ping(void *d,struct xdg_wm_base *w,uint32_t serial) {
    xdg_wm_base_pong(w,serial);
}
static const struct xdg_wm_base_listener wm_listener={.ping=ping};
static void configured_surface(void *d,struct xdg_surface *s,uint32_t serial) {
    xdg_surface_ack_configure(s,serial);
    configured=1;
}
static const struct xdg_surface_listener x_listener={.configure=configured_surface};
static void size_event(void *d,struct xdg_toplevel *t,int32_t w,int32_t h,struct wl_array *states) {
    if (w<=0 || h<=0) return;
    if (sw && (w!=sw || h!=sh)) closed=-2;
    width=w; height=h;
}
static void close_event(void *d,struct xdg_toplevel *t) { closed=-1; }
static const struct xdg_toplevel_listener top_listener={.configure=size_event,.close=close_event};
static void geometry(void *d,struct wl_output *o,int32_t x,int32_t y,int32_t w,int32_t h,
                     int32_t sub,const char *make,const char *model,int32_t transform) {}
static void mode(void *d,struct wl_output *o,uint32_t flags,int32_t w,int32_t h,int32_t hz) {
    struct monitor *m=d;
    if (flags&WL_OUTPUT_MODE_CURRENT) { m->w=w; m->h=h; }
}
static void done(void *d,struct wl_output *o) {}
static void scale(void *d,struct wl_output *o,int32_t k) { ((struct monitor*)d)->scale=k>0?k:1; }
static void name_event(void *d,struct wl_output *o,const char *name) {
    snprintf(((struct monitor*)d)->name,64,"%s",name);
}
static void description(void *d,struct wl_output *o,const char *s) {}
static const struct wl_output_listener out_listener={
    .geometry=geometry,.mode=mode,.done=done,.scale=scale,.name=name_event,.description=description
};
static void keymap(void *d,struct wl_keyboard *k,uint32_t fmt,int32_t fd,uint32_t size) { close(fd); }
static void enter(void *d,struct wl_keyboard *k,uint32_t n,struct wl_surface *s,struct wl_array *keys) {}
static void leave(void *d,struct wl_keyboard *k,uint32_t n,struct wl_surface *s) {}
static void key(void *d,struct wl_keyboard *k,uint32_t n,uint32_t ms,uint32_t code,uint32_t state) {
    if (state!=WL_KEYBOARD_KEY_STATE_PRESSED) return;
    switch (code) {
        case KEY_Q: case KEY_BACKSPACE: case KEY_ESC: closed=-1; break;
        case KEY_ENTER: case KEY_SPACE: case KEY_PLAYPAUSE: case KEY_PLAY: case KEY_PAUSE: event=1; break;
        case KEY_A: case KEY_LEFT: case KEY_PREVIOUSSONG: event=2; break;
        case KEY_D: case KEY_RIGHT: case KEY_NEXTSONG: event=3; break;
        case KEY_W: case KEY_UP: case KEY_VOLUMEUP: case KEY_EQUAL: event=4; break;
        case KEY_S: case KEY_DOWN: case KEY_VOLUMEDOWN: case KEY_MINUS: event=5; break;
        case KEY_M: case KEY_MUTE: event=6; break;
        case KEY_V: event=7; break;
        case KEY_L: event=9; break;
        case KEY_B: event=10; break;
    }
}
static void modifiers(void *d,struct wl_keyboard *k,uint32_t n,uint32_t a,uint32_t b,uint32_t c,uint32_t e) {}
static const struct wl_keyboard_listener key_listener={
    .keymap=keymap,.enter=enter,.leave=leave,.key=key,.modifiers=modifiers
};
static void pointer_enter(void *d,struct wl_pointer *p,uint32_t n,struct wl_surface *s,wl_fixed_t x,wl_fixed_t y) {
    wl_pointer_set_cursor(p,n,NULL,0,0);
    px=wl_fixed_to_double(x); py=wl_fixed_to_double(y);
}
static void pointer_leave(void *d,struct wl_pointer *p,uint32_t n,struct wl_surface *s) {}
static void motion(void *d,struct wl_pointer *p,uint32_t ms,wl_fixed_t x,wl_fixed_t y) {
    px=wl_fixed_to_double(x); py=wl_fixed_to_double(y);
}
static void button(void *d,struct wl_pointer *p,uint32_t n,uint32_t ms,uint32_t code,uint32_t state) {
    if (state==WL_POINTER_BUTTON_STATE_PRESSED && code==BTN_LEFT) event=8;
}
static void axis(void *d,struct wl_pointer *p,uint32_t ms,uint32_t axis,wl_fixed_t val) {
    if (axis==WL_POINTER_AXIS_VERTICAL_SCROLL) event=val<0?4:5;
}
static const struct wl_pointer_listener pointer_listener={
    .enter=pointer_enter,.leave=pointer_leave,.motion=motion,.button=button,.axis=axis
};
static void caps(void *d,struct wl_seat *s,uint32_t caps) {
    if ((caps&WL_SEAT_CAPABILITY_KEYBOARD) && !kbd) {
        kbd=wl_seat_get_keyboard(s);
        wl_keyboard_add_listener(kbd,&key_listener,NULL);
    }
    if ((caps&WL_SEAT_CAPABILITY_POINTER) && !pointer) {
        pointer=wl_seat_get_pointer(s);
        wl_pointer_add_listener(pointer,&pointer_listener,NULL);
    }
}
static const struct wl_seat_listener seat_listener={.capabilities=caps};
static void global(void *d,struct wl_registry *r,uint32_t id,const char *iface,uint32_t v) {
    if (!strcmp(iface,"wl_compositor")) {
        compositor=wl_registry_bind(r,id,&wl_compositor_interface,v<4?v:4);
    } else if (!strcmp(iface,"wl_shm")) {
        shm=wl_registry_bind(r,id,&wl_shm_interface,1);
    } else if (!strcmp(iface,"xdg_wm_base")) {
        wm=wl_registry_bind(r,id,&xdg_wm_base_interface,1);
        xdg_wm_base_add_listener(wm,&wm_listener,NULL);
    } else if (!strcmp(iface,"wp_viewporter")) {
        porter=wl_registry_bind(r,id,&wp_viewporter_interface,1);
    } else if (!strcmp(iface,"wl_output") && nmon<12) {
        struct monitor *m=&monitors[nmon++];
        m->id=id; m->scale=1;
        m->out=wl_registry_bind(r,id,&wl_output_interface,v<4?v:4);
        wl_output_add_listener(m->out,&out_listener,m);
    } else if (!strcmp(iface,"wl_seat") && !seat) {
        seat=wl_registry_bind(r,id,&wl_seat_interface,1);
        wl_seat_add_listener(seat,&seat_listener,NULL);
    }
}
static void drop(void *d,struct wl_registry *r,uint32_t id) {
    if (monitor && monitor->id==id) closed=-2;
}
static const struct wl_registry_listener reg_listener={.global=global,.global_remove=drop};
/* Release pages only after Wayland has released the artwork. Both UI
 * generations are invalidated on the way back from video. */
static void discard_art(struct slot *s) {
    if (!s->busy && s->pixels) {
        int res=madvise(s->pixels,(size_t)fw*fh*4,MADV_REMOVE);
        (void)res;
    }
}
static void freed(void *d,struct wl_buffer *b) {
    struct slot *s=d;
    s->busy=0;
    if (video_active) discard_art(s);
}
static const struct wl_buffer_listener b_listener={.release=freed};

static int32_t score(const struct monitor *m,int tv) {
    int area=(int)fmin(100000000.,(double)m->w*m->h);
    if (!strncmp(m->name,"HEADLESS",8) || !strncmp(m->name,"NOOP",4)) return -200000000;
    int preferred=tv ? !strncmp(m->name,"HDMI",4)
                     : (!strncmp(m->name,"SPI",3)||!strncmp(m->name,"DSI",3));
    return preferred*100000001+(tv?area:-area);
}
static int make_buffer(struct slot *s) {
    int fd=memfd_create("zero-music",MFD_CLOEXEC);
    if (fd<0) return -1;
    int bytes=fw*fh*4;
    if (ftruncate(fd,bytes)<0) {close(fd); return -1;}
    s->pixels=mmap(NULL,bytes,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
    if (s->pixels==MAP_FAILED) { close(fd); return -1; }
    struct wl_shm_pool *pool=wl_shm_create_pool(shm,fd,bytes);
    close(fd);
    if (!pool) return -1;
    s->buffer=wl_shm_pool_create_buffer(pool,0,fw,fh,fw*4,WL_SHM_FORMAT_XRGB8888);
    wl_shm_pool_destroy(pool);
    if (!s->buffer) return -1;
    return wl_buffer_add_listener(s->buffer,&b_listener,s);
}
static struct frames *reader;
static int notify_fd=-1;
static int max_video_height=360;
void zm_video_limit(int height) {
    max_video_height=(height==240 || height==480)?height:360;
}
void zm_video_signal(int fd) { notify_fd=fd; }
int zm_wait(int timeout) {
    if (!display || wl_display_dispatch_pending(display)<0) return -2;
    if (closed) return closed;
    struct pollfd f[2]={{.fd=wl_display_get_fd(display),.events=POLLIN},
                        {.fd=notify_fd,.events=POLLIN}};
    if (wl_display_flush(display)<0) {
        if (errno!=EAGAIN) return -2;
        f[0].events|=POLLOUT;
    }
    /* Older decoders and filesystems without FIFOs use bounded polling. */
    if (video_active && timeout>6 && (!reader || !atomic_load(&reader->notifies) || notify_fd<0))
        timeout=6;
    int ok=poll(f,2,event?0:timeout);
    if (ok<0 && errno!=EINTR) return -2;
    if (ok>0) {
        if (f[0].revents&(POLLHUP|POLLERR|POLLNVAL)) return -2;
        if (f[1].revents&POLLIN) {
            unsigned char buf[128];
            ssize_t n=read(notify_fd,buf,sizeof buf);
            (void)n;
        }
        if ((f[0].revents&POLLIN) && wl_display_dispatch(display)<0) return -2;
    }
    int res=event;
    event=0;
    return closed?closed:res;
}

/* Return the backing size, keeping the desktop at its original resolution. */
int zm_size(int w,int h,int can_scale,int *dims) {
    if (w<=0 || h<=0 || w>8192 || h>8192) return -1;
    double scale=getenv("ZERO_LITE") ? 0.625 : 1.0;
    double k=can_scale ? fmin(1.0,fmin(1280.0*scale/w,720.0*scale/h)) : 1;
    dims[0]=(int)lround(w*k); dims[1]=(int)lround(h*k);
    return dims[0]>0 && dims[1]>0 && dims[0]*dims[1]<=2304000 ? 0 : -1;
}

int zm_start(int television,int *dims) {
    display=wl_display_connect(NULL);
    if (!display) return -1;
    struct wl_registry *reg=wl_display_get_registry(display);
    wl_registry_add_listener(reg,&reg_listener,NULL);
    if (wl_display_roundtrip(display)<0 || wl_display_roundtrip(display)<0 ||
        !wm || !compositor || !shm) return -1;
    for (int i=0;i<nmon;i++)
        if (!monitor || score(&monitors[i],television)>score(monitor,television)) monitor=&monitors[i];
    surface=wl_compositor_create_surface(compositor);
    struct xdg_surface *xdg=xdg_wm_base_get_xdg_surface(wm,surface);
    xdg_surface_add_listener(xdg,&x_listener,NULL);
    struct xdg_toplevel *top=xdg_surface_get_toplevel(xdg);
    xdg_toplevel_add_listener(top,&top_listener,NULL);
    xdg_toplevel_set_title(top,"ZERO Music");
    xdg_toplevel_set_app_id(top,"zero-music");
    xdg_toplevel_set_fullscreen(top,monitor?monitor->out:NULL);
    wl_surface_commit(surface);
    for (int i=0;i<30 && !configured;++i) if (zm_wait(100)<0) return -1;
    if (!configured) return -1;
    sw=width?width:monitor?monitor->w/monitor->scale:0;
    sh=height?height:monitor?monitor->h/monitor->scale:0;
    if (zm_size(sw,sh,porter!=NULL,dims)<0) return -1;
    fw=dims[0]; fh=dims[1];
    if (porter) {
        struct wp_viewport *viewport=wp_viewporter_get_viewport(porter,surface);
        if (!viewport) return -1;
        wp_viewport_set_destination(viewport,sw,sh);
    }
    struct wl_region *opaque=wl_compositor_create_region(compositor);
    wl_region_add(opaque,0,0,sw,sh);
    wl_surface_set_opaque_region(surface,opaque);
    wl_region_destroy(opaque);
    if (make_buffer(&slots[0])<0 || make_buffer(&slots[1])<0) return -1;
    return 0;
}
int zm_free(void) { return !slots[0].busy?0:!slots[1].busy?1:-1; }
void zm_geometry(int *dims) { dims[0]=sw; dims[1]=sh; }
void *zm_pixels(int index) { return index==0||index==1?slots[index].pixels:NULL; }
int zm_x(void) { return (int)(px*fw/sw); }
int zm_y(void) { return (int)(py*fh/sh); }
void zm_present(int index,const int *areas,int n) {
    if (index<0 || index>1 || slots[index].busy || !surface) return;
    struct slot *s=&slots[index];
    s->busy=1;
    wl_surface_attach(surface,s->buffer,0,0);
    if (!n || wl_surface_get_version(surface)<4) wl_surface_damage(surface,0,0,INT_MAX,INT_MAX);
    else for (int i=0;i<n;i++,areas+=4)
        wl_surface_damage_buffer(surface,areas[0],areas[1],areas[2],areas[3]);
    wl_surface_commit(surface);
    wl_display_flush(display);
}

/* Producer API. Loading this library in the decoder does not connect to
 * Wayland. The file descriptor is locked by the decoder for its lifetime. */
static struct frames *writer;
int zm_feed_open(int fd,int *dims) {
    if (writer || !(writer=frames_open(fd))) return -1;
    dims[0]=writer->width;
    dims[1]=writer->height;
    return 0;
}
void *zm_feed_pixels(int i) {
    if (!writer || i<0 || i>=FRAME_COUNT) return NULL;
    return (char *)writer+FRAME_START+i*frame_bytes(writer->width,writer->height);
}
int zm_feed_free(void) { return frames_claim(writer); }
static int publish_fd=-1;
void zm_feed_notifications(const char *path) {
    char name[PATH_MAX];
    int n=snprintf(name,sizeof name,"%s.wake",path);
    if (!writer || n<1 || n>=(int)sizeof name) return;
    int fd=open(name,O_RDWR|O_NONBLOCK|O_CLOEXEC|O_NOFOLLOW);
    if (fd<0) return;
    struct stat st;
    if (fstat(fd,&st) || !S_ISFIFO(st.st_mode) || st.st_uid!=getuid() || (st.st_mode&077)) {
        close(fd);
        return;
    }
    publish_fd=fd;
    atomic_store(&writer->notifies,1);
}
void zm_feed_publish(int i) {
    frames_publish(writer,i);
    if (publish_fd>=0 && write(publish_fd,"f",1)<0 && errno!=EAGAIN)
        atomic_store(&writer->notifies,0);
}
unsigned zm_feed_count(void) { return atomic_load(&writer->presented); }
int zm_feed_online(void) { return atomic_load(&writer->online); }

/* Consumer API. These buffers and the Cairo UI use the same wl_surface.
 * Resize through wp_viewporter, limiting video conversion to the selected rendition. */
static struct wl_buffer *video_buffers[FRAME_COUNT];
static int video_indexes[FRAME_COUNT];
static void video_free(void *data,struct wl_buffer *b) {
    int i=*(int *)data;
    if (reader && video_buffers[i]==b) frames_release(reader,i);
}
static const struct wl_buffer_listener video_listener={.release=video_free};

void zm_video_close(void) {
    video_active=0;
    notify_fd=-1;
    if (!reader) return;
    atomic_store(&reader->online,0);
    for (int i=0;i<FRAME_COUNT;i++) {
        if (video_buffers[i]) wl_buffer_destroy(video_buffers[i]);
        video_buffers[i]=NULL;
    }
    munmap(reader,frames_length(reader->width,reader->height));
    reader=NULL;
}

int zm_video_open(int fd) {
    if (!surface || reader) return -1;
    double k=porter ? fmin(1.0,fmin(max_video_height*16.0/(9*sw),(double)max_video_height/sh)) : 1;
    int w=(int)lround(sw*k), h=(int)lround(sh*k);
    if (porter) {
        w=(w+1)&~1;
        h=(h+1)&~1;
    }
    /* Without viewporter the compositor needs a real full-size buffer. */
    if (!(reader=frames_create(fd,w,h))) return -1;
    struct wl_shm_pool *pool=wl_shm_create_pool(shm,fd,frames_length(w,h));
    if (!pool) { zm_video_close(); return -1; }
    for (int i=0;i<FRAME_COUNT;i++) {
        int offset=FRAME_START+i*frame_bytes(w,h);
        video_buffers[i]=wl_shm_pool_create_buffer(pool,offset,w,h,w*4,WL_SHM_FORMAT_XRGB8888);
        video_indexes[i]=i;
        if (!video_buffers[i] ||
            wl_buffer_add_listener(video_buffers[i],&video_listener,&video_indexes[i])) {
            wl_shm_pool_destroy(pool);
            zm_video_close();
            return -1;
        }
    }
    wl_shm_pool_destroy(pool);
    return 0;
}

int zm_video_show(void) {
    if (!reader || closed) return 0;
    int i=frames_take(reader);
    if (i<0) return 0;
    wl_surface_attach(surface,video_buffers[i],0,0);
    wl_surface_damage(surface,0,0,INT_MAX,INT_MAX);
    wl_surface_commit(surface);
    if (wl_display_flush(display)<0 && errno!=EAGAIN) {
        closed=-2;
        return 0;
    }
    if (!video_active) {
        video_active=1;
        for (int j=0;j<2;j++) discard_art(&slots[j]);
    }
    atomic_fetch_add(&reader->presented,1);
    return 1;
}

/* libmpv calls this from a decoder thread. Do not enter Python or libmpv
 * from that thread. Coalesce redraw notices while the producer is busy. */
#include <sys/eventfd.h>
static int wake_fd=-1;
int zm_feed_events(void) {
    wake_fd=eventfd(0,EFD_NONBLOCK|EFD_CLOEXEC);
    return wake_fd<0 ? -1 : 0;
}
void zm_feed_wake(void *unused) {
    uint64_t one=1;
    ssize_t result=write(wake_fd,&one,sizeof(one));
    (void)result;
}
void zm_feed_wait(int ms) {
    struct pollfd fd={.fd=wake_fd,.events=POLLIN};
    uint64_t count;
    if (poll(&fd,1,ms)>0) {
        ssize_t result=read(wake_fd,&count,sizeof(count));
        (void)result;
    }
}
