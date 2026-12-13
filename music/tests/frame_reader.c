/* Offscreen consumer for testing the exact production shared buffer protocol.
 * No Wayland API is involved in this check. */
#define _GNU_SOURCE
#include <unistd.h>
#include <sys/mman.h>
#include <stdint.h>
#include "../frames.h"

static struct frames *reader;
static int previous=-1, first=-1;
static unsigned changes;
static uint32_t fingerprint;
static int red_edge;

int zm_video_open(int fd) {
    reader=frames_create(fd,640,360);
    previous=first=-1;
    changes=fingerprint=red_edge=0;
    return reader?0:-1;
}

int zm_video_show(void) {
    if (!reader) return 0;
    int i=frames_take(reader);
    if (i<0) return 0;
    const unsigned char *p=(unsigned char *)reader+FRAME_START+i*frame_bytes(640,360);
    if (p[4*(640*8+8)+2]>190) ++red_edge;
    uint32_t sum=0;
    for (int j=0;j<640*360;j+=503) sum=sum*31+p[4*j]+p[4*j+1]+p[4*j+2];
    if (first<0) first=i;
    else if (sum!=fingerprint) ++changes;
    fingerprint=sum;
    frames_release(reader,previous);
    previous=i;
    atomic_fetch_add(&reader->presented,1);
    return 1;
}

int zm_changes(void) { return changes; }
int zm_edge(void) { return red_edge; }
void zm_video_close(void) {
    atomic_store(&reader->online,0);
    munmap(reader,frames_length(640,360));
    reader=NULL;
}

int lifecycle(int fd) {
    struct frames *q=frames_create(fd,640,360);
    if (!q) return -1;
    struct frames *w=frames_open(fd);
    if (!w) return -2;
    int a=frames_claim(w), b=frames_claim(w);
    frames_publish(w,a);
    if (frames_take(q)!=a) return -3;
    frames_publish(w,b);
    int c=frames_claim(w);
    if (a==c || b==c || frames_claim(w)!=-1) return -4;
    frames_publish(w,c);
    if (frames_take(q)!=c || frames_claim(w)!=b || frames_take(q)!=-1) return -5;
    frames_release(q,a);
    if (frames_claim(w)!=a) return -6;
    atomic_store(&q->online,0);
    if (frames_claim(w)!=-2) return -7;
    munmap(w,frames_length(640,360));
    munmap(q,frames_length(640,360));
    return 0;
}
