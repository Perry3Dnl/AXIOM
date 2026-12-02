package nl.perry3d.axiom.ui;
import android.graphics.*;
import android.os.*;
import android.view.*;
import androidx.test.core.app.*;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import org.junit.*;
import org.junit.runner.RunWith;
import java.util.concurrent.atomic.*;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class LabTest {
    interface Check { boolean ok(LabActivity a); }
    private void waitFor(ActivityScenario<LabActivity> s,Check check) throws Exception {
        long end=SystemClock.elapsedRealtime()+60000;
        while(SystemClock.elapsedRealtime()<end) {
            AtomicBoolean ok=new AtomicBoolean();
            s.onActivity(a -> { assertEquals(a.lastError,"",a.lastError); ok.set(check.ok(a)); });
            if(ok.get()) return;
            Thread.sleep(100);
        }
        fail("UI lab did not reach expected frame");
    }
    private int pixel(LabActivity a,int x,int y) { return a.surface.image.getPixel(x,y); }
    private void touch(ActivityScenario<LabActivity> s,int x,int y) {
        s.onActivity(a -> {
            View v=a.surface;
            float scale=Math.min(v.getWidth()/160f,v.getHeight()/128f);
            float px=(v.getWidth()-160*scale)/2+(x+0.5f)*scale;
            float py=(v.getHeight()-128*scale)/2+(y+0.5f)*scale;
            long time=SystemClock.uptimeMillis();
            MotionEvent down=MotionEvent.obtain(time,time,MotionEvent.ACTION_DOWN,px,py,0);
            MotionEvent up=MotionEvent.obtain(time,time+10,MotionEvent.ACTION_UP,px,py,0);
            v.dispatchTouchEvent(down); v.dispatchTouchEvent(up);
            down.recycle(); up.recycle();
        });
    }
    @Test public void actualAxiomControlsAnimationTimingAndRecreation() throws Exception {
        try(ActivityScenario<LabActivity> s=ActivityScenario.launch(LabActivity.class)) {
            waitFor(s,a -> a.timing.draws>=3&&a.surface.ready);
            s.onActivity(a -> {
                assertTrue(a.workerPid>0&&a.workerPid!=android.os.Process.myPid());
                assertEquals(0xff16243a,pixel(a,14,108));
                assertEquals(0xff50dfc0,pixel(a,8,36));
                assertTrue(a.timing.responseMs>0);
            });
            touch(s,14,108);
            waitFor(s,a -> a.surface.image!=null&&pixel(a,14,108)==0xff50dfc0);
            touch(s,10,84);
            waitFor(s,a -> a.surface.image!=null&&pixel(a,8,36)==0xff16243a);
            touch(s,110,84);
            // N2 has a lit leftmost pixel on its second glyph row; N1 does not.
            waitFor(s,a -> a.surface.image!=null&&pixel(a,132,5)==0xff50dfc0);
            s.recreate();
            waitFor(s,a -> a.timing.draws>=2);
            s.onActivity(a -> { assertEquals(0xff16243a,pixel(a,14,108)); assertEquals(0xff50dfc0,pixel(a,8,36)); });
        }
    }
    @Test public void measuredFpsAndResponseUseDrawTimes() {
        FrameTiming t=new FrameTiming();
        t.presented(1000000000L);
        t.sent(1010000000L); t.presented(1035000000L);
        assertEquals(25,t.responseMs);
        t.presented(2000000000L);
        assertEquals(2,t.fps); assertEquals(3,t.draws);
        t.sent(2100000000L); t.presented(2210000000L);
        assertEquals(110,t.responseMs);
        t.reset(); assertEquals(0,t.draws); assertEquals(0,t.fps);
    }
}
