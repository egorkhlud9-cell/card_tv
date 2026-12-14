/* ZERO Music. Decoded A2DP PCM -> bounded jitter buffer -> PipeWire via Pulse.
 * The reader never waits for a screen update, D-Bus or an audio server write.
 * One writer per monotonic index. Frames are always stereo signed 16-bit. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <pthread.h>
#include <pulse/error.h>
#include <pulse/simple.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define CAP 131072u
#define MASK (CAP-1)
#define BLOCK 960u
#define NLEVELS 48
typedef struct { int16_t l, r; } Frame;
static Frame q[CAP];
static _Atomic uint64_t produced, consumed, overflow, last_packet;
static _Atomic bool finished, failed;
static unsigned rate, channels, bytes, bits, prefill;
static int stats_fd = -1;
static bool probe;

static uint64_t ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec/1000000;
}
static void nap(unsigned t) {
    struct timespec d = {t / 1000, (long)(t % 1000) * 1000000};
    while (nanosleep(&d, &d) && errno == EINTR) {}
}

static inline int16_t sample(const uint8_t *p) {
    unsigned i = bits / 8 - 2;
    return (int16_t)(p[i] | ((uint16_t)p[i+1] << 8));
}

static void *read_pcm(void *arg) {
    (void)arg;
    uint8_t data[16384 + 8];
    size_t tail = 0, stride = bytes*channels;
    struct pollfd f = {.fd=STDIN_FILENO,.events=POLLIN};
    for (;;) {
        int ok = poll(&f, 1, -1);
        if (ok < 0 && errno == EINTR) continue;
        if (ok < 0) { perror("poll"); failed = true; break; }
        ssize_t n = read(f.fd, data+tail, sizeof(data)-tail);
        if (n < 0 && (errno == EAGAIN || errno == EINTR)) continue;
        if (n <= 0) {
            if (n < 0) { perror("read"); failed = true; }
            break;
        }
        size_t length = tail + (size_t)n, frames = length / stride;
        uint64_t w = produced, free_frames = CAP - (w-consumed);
        size_t write_n = frames < free_frames ? frames : free_frames;
        if (write_n < frames) overflow += frames-write_n;
        for (size_t i=0; i<write_n; ++i) {
            const uint8_t *p = data+i*stride;
            int16_t left = sample(p);
            q[(w+i)&MASK] = (Frame){left, channels == 1 ? left : sample(p+bytes)};
        }
        last_packet = ms();
        produced = w+write_n;
        tail = length % stride;
        memmove(data, data+length-tail, tail);
    }
    finished = true;
    return NULL;
}

static pa_simple *stream;
static const char *device;
static struct timespec probe_deadline;
static int sound(const Frame *frames, size_t count) {
    if (probe) {
        if (fwrite(frames,sizeof(Frame),count,stdout) != count) return -1;
        /* Model a fixed-rate sink. Relative sleeps accumulate scheduler
         * latency and can hide a real underrun in the recovery test. */
        probe_deadline.tv_nsec+=(long)(count*1000000000ULL/rate);
        if (probe_deadline.tv_nsec>=1000000000L) {
            probe_deadline.tv_nsec-=1000000000L;
            probe_deadline.tv_sec++;
        }
        int rc;
        do {
            rc=clock_nanosleep(CLOCK_MONOTONIC,TIMER_ABSTIME,&probe_deadline,NULL);
        } while (rc==EINTR);
        if (rc) return -1;
        return 0;
    }
    int err;
    if (!stream) {
        pa_sample_spec spec = {PA_SAMPLE_S16LE, rate, 2};
        const uint32_t bps = rate * sizeof(Frame);
        pa_buffer_attr a = { .maxlength=UINT32_MAX, .tlength=bps*110/1000,
            .prebuf=UINT32_MAX, .minreq=bps/50, .fragsize=UINT32_MAX };
        /* Re-evaluate the selected output after every pause, including when
         * a cable was inserted while there was no live PulseAudio stream. */
        const char *target=!strcmp(device,"@DEFAULT_SINK@") ? NULL : device;
        stream = pa_simple_new(NULL, "ZERO Music", PA_STREAM_PLAYBACK, target,
                               "Bluetooth Music", &spec, NULL, &a, &err);
        if (!stream) {
            fprintf(stderr, "Audio open: %s\n", pa_strerror(err));
            return -1;
        }
    }
    if (pa_simple_write(stream, frames, count*sizeof(Frame), &err) < 0) {
        fprintf(stderr, "Audio write: %s\n", pa_strerror(err));
        return -1;
    }
    return 0;
}

static void close_stream(void) {
    if (!stream) return;
    int err;
    pa_simple_drain(stream,&err);
    pa_simple_free(stream);
    stream=NULL;
}

static unsigned refills, trimmed;
static uint8_t levels[NLEVELS];
static void report(unsigned depth) {
    char text[512];
    int n = snprintf(text,sizeof(text),"%llu %u %u %u %llu %u ",
       (unsigned long long)ms(),depth*1000/rate,rate,refills,
       (unsigned long long)overflow,trimmed);
    for (int i=0;i<NLEVELS;++i) {
        static const char hex[]="0123456789abcdef";
        text[n++]=hex[levels[i]>>4]; text[n++]=hex[levels[i]&15];
    }
    n+=snprintf(text+n,sizeof(text)-n," %u\n",prefill*1000/rate);
    if (stats_fd >= 0) {
        ssize_t written=pwrite(stats_fd,text,(size_t)n,0);
        if (written<0) { close(stats_fd); stats_fd=-1; }
    }
}

/* Keep the two clocks aligned without changing the server's clock or quantum.
 * Normally the samples are copied unchanged. Correct persistent drift only
 * outside a dead band and interpolate with a continuous fractional position. */
static double phase, speed=1.0, average;
static unsigned settling;
static inline int16_t mix16(int16_t a, int16_t b, double x) {
    return (int16_t)(a+(b-a)*x);
}
static unsigned render(Frame *out, unsigned frames, unsigned depth, bool start) {
    uint64_t r=consumed;
    double target=(double)prefill-rate*(probe ? 0.0 : .095);
    /* A slow first write or a draining tail is not evidence of clock drift.
     * Let the two clocks run for two seconds after each prefill. Keep
     * tracking depth during this time, but do not resample the attack. */
    if (start) {
        average=target;
        settling=rate*2;
    } else if (!finished) {
        average+=.008*(depth-average);
    }
    double error=(average-target)/rate;
    double adjust=error > .030 ? error-.030 : error < -.030 ? error+.030 : 0;
    if (settling) {
        settling=frames>=settling ? 0 : settling-frames;
        adjust=0;
    }
    double desired=1.0+fmax(-.003, fmin(.003,adjust*.04));
    speed += .03*(desired-speed);
    if (depth < frames+4) { speed=1.0; phase=0; }
    if (speed == 1.0 && phase == 0) {
        for (unsigned i=0; i<frames; ++i) out[i]=q[(r+i)&MASK];
        r+=frames;
    } else {
        for (unsigned i=0; i<frames; ++i) {
            Frame a=q[r&MASK], b=q[(r+1)&MASK];
            out[i]=(Frame){mix16(a.l,b.l,phase),mix16(a.r,b.r,phase)};
            phase+=speed;
            unsigned step=(unsigned)phase;
            phase-=step;
            r+=step;
        }
    }
    consumed=r;
    return frames;
}

static void fade(Frame *data,unsigned n,bool in) {
    unsigned len = rate/250;
    if (len>n) len=n;
    for (unsigned i=0;i<len;i++) {
        unsigned j=in ? i : n-1-i;
        data[j].l=(int16_t)((int)data[j].l*(int)i/(int)len);
        data[j].r=(int16_t)((int)data[j].r*(int)i/(int)len);
    }
}

static int play(void) {
    Frame out[BLOCK];
    const unsigned block=rate/100;
    bool primed=false;
    unsigned ticks=0, peak=0;
    uint64_t last_report=0, idle_since=0;
    const unsigned base=prefill;
    const Frame silence[BLOCK]={{0,0}};
    for (;;) {
        bool end=finished;
        unsigned depth=(unsigned)(produced-consumed);
        uint64_t last=last_packet, now=ms();
        bool quiet=end || (last && now>last+240);
        if (!depth && end) break;
        if (now-last_report>=200) {
            report(depth);
            last_report=now;
        }
        if (primed && !depth) {
            primed=false;
            refills++;
            idle_since=now;
            if (!end) prefill=(unsigned)fmin(rate*1.0,fmax(base,prefill+rate/10));
            memset(levels,0,sizeof(levels));
            peak=ticks=0;
            fprintf(stderr,"PCM empty #%u, input gap %llu ms\n",refills,
                    (unsigned long long)(now>=last ? now-last : 0));
        }
        if (!primed && (!depth || (depth<prefill && !quiet))) {
            // Keep the HDMI clock alive through short interruptions.
            if (stream && now-idle_since<2000) {
                if (sound(silence,block)<0) return 1;
            } else {
                if (stream) close_stream();
                if (idle_since && now-idle_since>=2000) prefill=base;
                nap(depth ? 5 : 20);
            }
            continue;
        }
        bool start=!primed;
        // Keep ordinary bursts intact. Discard only at a near-full ring.
        if (depth>CAP-rate/10 && !end) {
            unsigned keep=prefill+rate/5;
            trimmed+=depth-keep;
            consumed+=depth-keep;
            depth=keep;
            start=true;
        }
        if (start) {
            speed=1;
            phase=0;
            if (probe) clock_gettime(CLOCK_MONOTONIC,&probe_deadline);
        }
        primed=true;
        unsigned n=render(out, depth<block ? depth : block,depth,start);
        if (start) fade(out,n,true);
        if (depth<=block && (quiet || now>=last+70)) fade(out,n,false);
        for (unsigned i=0;i<n;i+=4) {
            unsigned l=(unsigned)abs(out[i].l), r=(unsigned)abs(out[i].r);
            if (l>peak) peak=l;
            if (r>peak) peak=r;
        }
        if (++ticks>=5) {
            memmove(levels,levels+1,NLEVELS-1);
            levels[NLEVELS-1]=(uint8_t)(sqrt(peak/32768.0)*255);
            ticks=peak=0;
        }
        if (sound(out,n)<0) return 1;
    }
    close_stream();
    report(0);
    if (probe) fprintf(stderr,"refills=%u overflow=%llu trimmed=%u\n",refills,
                       (unsigned long long)overflow,trimmed);
    return failed ? 1 : 0;
}

int main(int argc, char **argv) {
    if (argc != 7) {
        fprintf(stderr,"usage: zero-pcm rate channels format buffer-ms output meter-path\n");
        return 2;
    }
    rate=(unsigned)strtoul(argv[1],NULL,10);
    channels=(unsigned)strtoul(argv[2],NULL,10);
    unsigned format=(unsigned)strtoul(argv[3],NULL,0);
    unsigned latency=(unsigned)strtoul(argv[4],NULL,10);
    device=argv[5];
    probe=!strcmp(device,"--probe");
    if ((rate!=32000 && rate!=44100 && rate!=48000 && rate!=88200 && rate!=96000) ||
        (channels!=1 && channels!=2) || latency<120 || latency>900 ||
        (format!=0x8210 && format!=0x8318 && format!=0x8418 && format!=0x8420)) {
        fprintf(stderr,"Unsupported PCM format or buffering parameters\n");
        return 2;
    }
    prefill=rate*latency/1000;
    bytes=(format>>8)&63;
    bits=format&255;
    stats_fd=open(argv[6],O_CREAT|O_WRONLY|O_NOFOLLOW|O_TRUNC|O_CLOEXEC,0600);
    signal(SIGPIPE,SIG_IGN);
    pthread_t tid;
    int rc=pthread_create(&tid,NULL,read_pcm,NULL);
    if (rc) { fprintf(stderr,"reader: %s\n",strerror(rc)); return 1; }
    rc=play();
    if (!rc) pthread_join(tid,NULL);
    return rc;
}
