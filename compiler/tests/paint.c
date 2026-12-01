/* Test helper: set the root window background of the X display to a known pattern
   pixel(x, y) = (r, g, b) = (x*7 % 256, y*13 % 256, (x + y) % 256). */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdio.h>
int main(void) {
    Display *d = XOpenDisplay(NULL); if (!d) { fprintf(stderr, "no display\n"); return 1; }
    int s = DefaultScreen(d); Window root = RootWindow(d, s);
    int w = DisplayWidth(d, s), h = DisplayHeight(d, s);
    Pixmap pm = XCreatePixmap(d, root, (unsigned)w, (unsigned)h, (unsigned)DefaultDepth(d, s));
    XImage *img = XGetImage(d, pm, 0, 0, (unsigned)w, (unsigned)h, AllPlanes, ZPixmap);
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++)
        XPutPixel(img, x, y, ((unsigned long)(x*7 % 256) << 16) | ((unsigned long)(y*13 % 256) << 8) | (unsigned long)((x+y) % 256));
    GC gc = XCreateGC(d, pm, 0, NULL);
    XPutImage(d, pm, gc, img, 0, 0, 0, 0, (unsigned)w, (unsigned)h);
    XSetWindowBackgroundPixmap(d, root, pm); XClearWindow(d, root); XSetCloseDownMode(d, RetainPermanent);
    XCloseDisplay(d); printf("painted %dx%d\n", w, h); return 0;
}
