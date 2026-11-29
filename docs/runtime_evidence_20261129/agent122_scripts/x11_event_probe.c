/* Real X11 guest event listener compiled in the guest with libX11.
   Logs only events actually delivered by the X server / window manager. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/time.h>
static const char *tn(int t) {
    switch(t) { case KeyPress: return "KeyPress"; case KeyRelease: return "KeyRelease";
    case ButtonPress: return "ButtonPress"; case ButtonRelease: return "ButtonRelease";
    case ConfigureNotify: return "ConfigureNotify"; case Expose: return "Expose";
    case MapNotify: return "MapNotify"; case DestroyNotify: return "DestroyNotify";
    case ClientMessage: return "ClientMessage"; default: return "Other"; }
}
int main(int argc, char **argv) {
    int want = argc > 1 ? atoi(argv[1]) : 12;
    double secs = argc > 2 ? atof(argv[2]) : 8.0;
    Display *d = XOpenDisplay(NULL);
    if (!d) { fprintf(stderr, "XOpenDisplay failed\n"); return 3; }
    Window w = XCreateSimpleWindow(d, DefaultRootWindow(d), 40, 40, 320, 240, 2,
                                   BlackPixel(d, 0), WhitePixel(d, 0));
    XStoreName(d, w, "CanopyX11Probe122");
    XSelectInput(d, w, KeyPressMask|KeyReleaseMask|ButtonPressMask|ButtonReleaseMask|
                       StructureNotifyMask|ExposureMask);
    XMapWindow(d, w); XFlush(d);
    char path[256]; snprintf(path, sizeof path, "%s/x11_events_%d.log",
        getenv("CANOPY_OUT") ? getenv("CANOPY_OUT") : ".", (int)getpid());
    FILE *f = fopen(path, "w"); if (!f) { perror("fopen"); return 2; }
    struct timeval tv; gettimeofday(&tv, NULL);
    fprintf(f, "X11_READY ts=%ld.%06ld pid=%d display=%s window=%lu\n",
            (long)tv.tv_sec, (long)tv.tv_usec, (int)getpid(), DisplayString(d), (unsigned long)w);
    fflush(f);
    int got = 0;
    struct timespec end; clock_gettime(CLOCK_MONOTONIC, &end); end.tv_sec += (time_t)secs;
    while (got < want) {
        struct timespec now; clock_gettime(CLOCK_MONOTONIC, &now);
        if (now.tv_sec >= end.tv_sec) break;
        if (!XPending(d)) { struct timespec z={0,20*1000000L}; nanosleep(&z,NULL); continue; }
        XEvent e; XNextEvent(d, &e);
        int x=0,y=0;
        if (e.type==KeyPress||e.type==KeyRelease||e.type==ButtonPress||e.type==ButtonRelease) { x=e.xkey.x; y=e.xkey.y; }
        if (e.type==ConfigureNotify) { x=e.xconfigure.width; y=e.xconfigure.height; }
        gettimeofday(&tv, NULL);
        fprintf(f, "XEVENT ts=%ld.%06ld pid=%d type=%s window=%lu x=%d y=%d total=%d\n",
            (long)tv.tv_sec,(long)tv.tv_usec,(int)getpid(),tn(e.type),(unsigned long)e.xany.window,x,y,++got);
        fflush(f);
    }
    gettimeofday(&tv, NULL);
    fprintf(f, "X11_RESULT ts=%ld.%06ld pid=%d events=%d status=%s\n", (long)tv.tv_sec,(long)tv.tv_usec,
        (int)getpid(), got, got > 0 ? "PASS_REAL_X11_DELIVERY" : "NO_EVENTS");
    fclose(f); XDestroyWindow(d,w); XCloseDisplay(d);
    return got > 0 ? 0 : 1;
}
