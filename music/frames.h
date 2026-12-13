/* One decoder, one Wayland client. Only the client owns the surface.
 * Ownership: free -> writing -> latest -> held by compositor -> free.
 * The decoder may replace an unclaimed frame, never a busy wl_buffer. */
#include <stdatomic.h>
#include <fcntl.h>
#include <sys/stat.h>

enum { FRAME_COUNT = 3, FRAME_START = 4096, FRAME_MAGIC = 0x5a4d4601 };
_Static_assert(ATOMIC_INT_LOCK_FREE == 2, "frame queue needs lock-free integers");
struct frames {
    int magic, width, height;
    atomic_int busy[FRAME_COUNT], latest, online;
    atomic_uint presented;
    atomic_int notifies;
};
_Static_assert(sizeof(struct frames) <= FRAME_START, "frame header too large");

static size_t frame_bytes(int w, int h) {
    if (w < 1 || h < 1 || w > 8192 || h > 8192 || w*h > 2304000) return 0;
    return (size_t)w*h*4;
}

static size_t frames_length(int w, int h) {
    size_t bytes = frame_bytes(w,h);
    return bytes ? FRAME_START + FRAME_COUNT*bytes : 0;
}

/* The descriptor belongs to the calling process. Only map private files.
 * A new inode is used per track. Old mappings are never truncated. */
static struct frames *frames_create(int fd, int w, int h) {
    size_t len = frames_length(w,h);
    struct stat st;
    if (!len || fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_size ||
        st.st_uid!=getuid() || (st.st_mode&077) || posix_fallocate(fd,0,len)) return NULL;
    struct frames *q=mmap(NULL,len,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
    if (q==MAP_FAILED) return NULL;
    q->magic=FRAME_MAGIC;
    q->width=w;
    q->height=h;
    for (int i=0;i<FRAME_COUNT;i++) atomic_init(&q->busy[i],0);
    atomic_init(&q->latest,-1);
    atomic_init(&q->presented,0);
    atomic_init(&q->notifies,0);
    atomic_init(&q->online,1);
    return q;
}

static struct frames *frames_open(int fd) {
    struct stat st;
    if (fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_uid!=getuid() ||
        (st.st_mode&077) || st.st_size<FRAME_START ||
        st.st_size>FRAME_START+FRAME_COUNT*2304000*4) return NULL;
    struct frames *q=mmap(NULL,st.st_size,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
    if (q==MAP_FAILED) return NULL;
    if (q->magic!=FRAME_MAGIC || frames_length(q->width,q->height)!=(size_t)st.st_size ||
        !atomic_load(&q->online)) {
        munmap(q,st.st_size);
        return NULL;
    }
    return q;
}

static void frames_release(struct frames *q,int i) {
    if (i>=0 && i<FRAME_COUNT) atomic_store(&q->busy[i],0);
}

static int frames_claim(struct frames *q) {
    if (!atomic_load(&q->online)) return -2;
    for (int i=0;i<FRAME_COUNT;i++)
        if (!atomic_exchange(&q->busy[i],1)) return i;
    return -1;
}

static void frames_publish(struct frames *q,int i) {
    if (i<0 || i>=FRAME_COUNT) return;
    frames_release(q,atomic_exchange(&q->latest,i));
}

static int frames_take(struct frames *q) {
    int i=atomic_exchange(&q->latest,-1);
    return i>=0 && i<FRAME_COUNT ? i : -1;
}
