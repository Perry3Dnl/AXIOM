package nl.perry3d.axiom.ui;
/** Measures unique bitmap draws, not vsync callbacks or panel refresh rate.
 * onDraw measures submission to Android's canvas, not physical scanout. */
final class FrameTiming {
    int fps,responseMs,draws;
    private long windowStart,sentAt;
    private int windowFrames;
    void reset() { fps=responseMs=draws=windowFrames=0; windowStart=sentAt=0; }
    void sent(long now) { sentAt=now; }
    void presented(long now) {
        draws++;
        if(sentAt>0) responseMs=(int)Math.min(9999,Math.max(0,(now-sentAt)/1000000));
        sentAt=0;
        if(windowStart==0) { windowStart=now; return; }
        windowFrames++;
        long elapsed=now-windowStart;
        if(elapsed>=1000000000L) {
            fps=(int)Math.min(999,windowFrames*1000000000L/elapsed);
            windowStart=now; windowFrames=0;
        }
    }
}
