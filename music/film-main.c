/* Playback uses the very same queue as the screen library. During an external
 * mpv handoff replace the old GUI with this small, sleeping process. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/syscall.h>
#include <sys/wait.h>

extern int zm_decode(int argc,char **argv);

int main(int argc,char **argv) {
    if (argc==2 && !strcmp(argv[1],"--check")) return 0;
    if (argc==4 && !strcmp(argv[1],"--watch-child")) {
        /* After first presentation the search process can surrender its
         * interpreter. Keep the same PID and process group for the receiver. */
        int pid=atoi(argv[2]), fd=atoi(argv[3]), status;
        if (pid<=1 || fd<3) return 3;
        char data[2048];
        ssize_t n;
        do n=read(fd,data,sizeof(data)); while (n>0 || (n<0 && errno==EINTR));
        close(fd);
        int result;
        do result=waitpid(pid,&status,0); while (result<0 && errno==EINTR);
        return (result==pid && WIFEXITED(status)) ? WEXITSTATUS(status) : 2;
    }
    if (argc>=5 && !strcmp(argv[1],"--wait-mpv")) {
        int pid=atoi(argv[2]);
        if (pid<=1) return 3;
        int fd=(int)syscall(SYS_pidfd_open,pid,0);
        if (fd>=0) {
            struct pollfd watch={.fd=fd,.events=POLLIN};
            while (poll(&watch,1,-1)<0 && errno==EINTR) {}
            close(fd);
        } else if (errno!=ESRCH) {
            while (access(argv[3],F_OK)==0) usleep(300000);
        }
        execv(argv[4],argv+4);
        return 3;
    }
    return zm_decode(argc-1,argv+1);
}
