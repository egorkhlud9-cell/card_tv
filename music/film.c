/* Muted video worker, separate from the receiver and the Wayland connection.
 * Runtime binding avoids making the display, or audio-only installs, depend
 * on the player development package. Only the libmpv.so.2 C ABI is used. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>

extern int zm_feed_open(int,int *);
extern int zm_feed_events(void);
extern int zm_feed_free(void);
extern int zm_feed_online(void);
extern void *zm_feed_pixels(int);
extern void zm_feed_publish(int);
extern void zm_feed_notifications(const char *);
extern unsigned zm_feed_count(void);
extern void zm_feed_wake(void *);
extern void zm_feed_wait(int);

typedef struct mpv_handle Player;
typedef struct mpv_render_context Renderer;
typedef struct { int type; void *data; } Param;
typedef struct { int id,error; uint64_t tag; void *data; } Event;
typedef struct { int reason,error; } End;
enum { NONE=0, SHUTDOWN=1, END_FILE=7, FILE_LOADED=8, END_ERROR=4 };
enum { API_TYPE=1, SW_SIZE=17, SW_FORMAT=18, SW_STRIDE=19, SW_POINTER=20 };
#define LOAD(name,ret,...) \
    ret (*name)(__VA_ARGS__) = (ret (*)(__VA_ARGS__))dlsym(lib,"mpv_" #name); \
    if (!name) { puts("Video renderer missing " #name); return 2; }

static double clock_s(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC,&t);
    return t.tv_sec+t.tv_nsec/1e9;
}

static int connect_pool(const char *path,int *dims) {
    int fd=-1;
    double until=clock_s()+2.5;
    do {
        fd=open(path,O_NOFOLLOW|O_RDWR|O_CLOEXEC);
        if (fd>=0 || errno!=ENOENT) break;
        usleep(30000);
    } while (clock_s()<until);
    if (fd<0 || flock(fd,LOCK_EX|LOCK_NB) || zm_feed_open(fd,dims) || zm_feed_events()) {
        if (fd>=0) close(fd);
        return -1;
    }
    zm_feed_notifications(path);
    return fd;
}

static int allowed(const char *name) {
    static const char *names[]={"start","end","input-ipc-server","user-agent","network-timeout",
        "demuxer-max-bytes","demuxer-max-back-bytes","vd-lavc-threads","hr-seek",
        "cache","cache-pause","framedrop","pause",NULL};
    for (int i=0;names[i];i++) if (!strcmp(name,names[i])) return 1;
    return 0;
}

static int play(void *lib,int argc,char **argv,int dims[2],const char *url) {
    LOAD(create,Player *,void)
    LOAD(initialize,int,Player *)
    LOAD(set_option_string,int,Player *,const char *,const char *)
    LOAD(command,int,Player *,const char **)
    LOAD(wait_event,Event *,Player *,double)
    LOAD(render_context_create,int,Renderer **,Player *,Param *)
    LOAD(render_context_set_update_callback,void,Renderer *,void (*)(void *),void *)
    LOAD(render_context_update,uint64_t,Renderer *)
    LOAD(render_context_render,int,Renderer *,Param *)
    LOAD(render_context_free,void,Renderer *)
    LOAD(terminate_destroy,void,Player *)
    LOAD(error_string,const char *,int)
    Player *p=create();
    if (!p) { puts("Video renderer create failed"); return 2; }
    Renderer *ctx=NULL;
    int rc=2,err=0;
    const char *defaults[][2]={
        {"config","no"},{"profile","sw-fast"},{"vo","libmpv"},{"audio","no"},{"sub","no"},
        {"osc","no"},{"hwdec","no"},{"terminal","no"},{"ytdl","no"},{"load-scripts","no"},
        {"audio-file-auto","no"},{"sub-auto","no"},{"osd-level","0"},{"video-unscaled","no"}
    };
    for (size_t i=0;i<sizeof(defaults)/sizeof(defaults[0]);i++) {
        err=set_option_string(p,defaults[i][0],defaults[i][1]);
        if (err<0) { printf("Video renderer option %s\n",defaults[i][0]); goto done; }
    }
    for (int i=0;i<argc-2;i++) {
        char key[64];
        if (strncmp(argv[i],"--",2)) continue;
        size_t n=strcspn(argv[i]+2,"=");
        if (!n || n>=sizeof(key)) continue;
        memcpy(key,argv[i]+2,n);
        key[n]=0;
        if (!allowed(key)) continue;
        const char *value=argv[i][n+2]=='=' ? argv[i]+n+3 : "yes";
        err=set_option_string(p,key,value);
        if (err<0) { printf("Video renderer option %s\n",key); goto done; }
    }
    if ((err=initialize(p))<0) goto done;
    Param init[]={{API_TYPE,"sw"},{0}};
    if ((err=render_context_create(&ctx,p,init))<0) goto done;
    render_context_set_update_callback(ctx,zm_feed_wake,NULL);
    size_t stride=(size_t)dims[0]*4;
    Param params[]={{SW_SIZE,dims},{SW_FORMAT,"bgr0"},{SW_STRIDE,&stride},{SW_POINTER,NULL},{0}};
    const char *cmd[]={"loadfile",url,NULL};
    if ((err=command(p,cmd))<0) goto done;
    unsigned baseline=zm_feed_count();
    int loaded=0,pending=0,started=0;
    double start=clock_s();
    while (zm_feed_online()) {
        zm_feed_wait(pending?4:50);
        for (;;) {
            Event *e=wait_event(p,0);
            if (!e || e->id==NONE) break;
            if (e->id==SHUTDOWN) { rc=started?0:2; goto done; }
            if (e->id==END_FILE) {
                End *end=e->data;
                if (end && end->reason==END_ERROR)
                    printf("Failed to open %s\n",error_string(end->error));
                else if (zm_feed_count()!=baseline) rc=0;
                else puts("Failed to open before EOF");
                goto done;
            }
            if (e->id==FILE_LOADED) loaded=1;
        }
        if (render_context_update(ctx)&1) pending=1;
        if (pending && loaded) {
            int idx=zm_feed_free();
            if (idx>=0) {
                params[3].data=zm_feed_pixels(idx);
                if ((err=render_context_render(ctx,params))<0) goto done;
                zm_feed_publish(idx);
                pending=0;
            }
        }
        if (!started && zm_feed_count()!=baseline) {
            started=1;
            printf("ZERO_FRAME %d %d %.3f\n",dims[0],dims[1],clock_s()-start);
            fflush(stdout);
        }
        if (!started && clock_s()-start>12) { puts("first frame timeout"); rc=124; goto done; }
    }
    rc=0;
done:
    if (err<0) printf("Video renderer %s\n",error_string(err));
    if (ctx) {
        render_context_set_update_callback(ctx,NULL,NULL);
        render_context_free(ctx);
    }
    terminate_destroy(p);
    return rc;
}

/* argv starts with the first option. A signed URI is provided on stdin. */
int zm_decode(int argc,char **argv) {
    if (argc<3 || strcmp(argv[argc-2],"--")) return 2;
    const char *pool=NULL,*url=argv[argc-1];
    for (int i=0;i<argc-2;i++)
        if (!strncmp(argv[i],"--zm-frames=",12)) pool=argv[i]+12;
    if (!pool) return 2;
    char address[65537];
    if (!strcmp(url,"-")) {
        size_t n=fread(address,1,sizeof(address),stdin);
        if (!n || n>65535 || memchr(address,0,n) || ferror(stdin)) return 2;
        address[n]=0;
        url=address;
    }
    int dims[2];
    int fd=connect_pool(pool,dims);
    if (fd<0) { puts("Video renderer fullscreen surface unavailable"); return 2; }
    void *lib=dlopen("libmpv.so.2",RTLD_NOW|RTLD_LOCAL);
    if (!lib) { puts("Video renderer no libmpv"); close(fd); return 2; }
    int result=play(lib,argc,argv,dims,url);
    close(fd);
    return result;
}
