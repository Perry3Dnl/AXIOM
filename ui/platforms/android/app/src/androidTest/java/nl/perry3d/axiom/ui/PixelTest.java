package nl.perry3d.axiom.ui;
import android.graphics.*;
import android.os.*;
import android.view.*;
import androidx.test.core.app.*;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import org.junit.*;
import org.junit.runner.RunWith;
import java.io.*;
import java.util.concurrent.atomic.*;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class PixelTest {
    private Bitmap golden(int n) throws Exception {
        try(InputStream in=InstrumentationRegistry.getInstrumentation().getContext().getAssets().open("expected-"+n+".png")) {
            return BitmapFactory.decodeStream(in);
        }
    }
    private void waitFrame(ActivityScenario<PixelActivity> s,int n,int minimum) throws Exception {
        Bitmap expected=golden(n);
        int[] wanted=new int[160*128]; expected.getPixels(wanted,0,160,0,0,160,128);
        long end=System.currentTimeMillis()+20000;
        while(System.currentTimeMillis()<end) {
            AtomicBoolean ok=new AtomicBoolean(false);
            s.onActivity(a -> {
                if(a.committedFrames>=minimum&&a.surface.ready&&a.surface.image!=null) {
                    int[] actual=new int[160*128];
                    a.surface.image.getPixels(actual,0,160,0,0,160,128);
                    ok.set(java.util.Arrays.equals(wanted,actual));
                }
            });
            if(ok.get()) return;
            Thread.sleep(50);
        }
        AtomicReference<String> diagnostic=new AtomicReference<>();
        s.onActivity(a -> diagnostic.set("frames="+a.committedFrames+", ready="+a.surface.ready+", pid="+a.workerPid+", error="+a.lastError));
        fail("No matching AXIOM frame "+n+"; "+diagnostic.get());
    }
    private void touch(ActivityScenario<PixelActivity> s,int x,int y) {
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
    @Test public void actualDisplayedPixelsRawTouchesDirtyUpdatesAndLifecycle() throws Exception {
        try(ActivityScenario<PixelActivity> s=ActivityScenario.launch(PixelActivity.class)) {
            waitFrame(s,0,1);
            s.onActivity(a -> { assertTrue(a.workerPid>0&&a.workerPid!=android.os.Process.myPid()); assertEquals(20480,a.lastChangedPixels); });
            touch(s,9,81); waitFrame(s,1,2);
            s.onActivity(a -> assertEquals(1728,a.lastChangedPixels));
            touch(s,76,81); waitFrame(s,1,3);
            s.onActivity(a -> assertEquals(0,a.lastChangedPixels));
            touch(s,85,81); waitFrame(s,0,4);
            s.recreate(); waitFrame(s,0,1);
            touch(s,9,81); waitFrame(s,1,2);
        }
    }
    @Test public void changedAxiomProgramDrawsSevenOnTheSameSurface() throws Exception {
        byte[] code;
        try(InputStream in=InstrumentationRegistry.getInstrumentation().getContext().getAssets().open("pixels-seven.axiom");
            ByteArrayOutputStream out=new ByteArrayOutputStream()) {
            byte[] b=new byte[4096]; int k; while((k=in.read(b))!=-1) out.write(b,0,k); code=out.toByteArray();
        }
        try(ActivityScenario<PixelActivity> s=ActivityScenario.launch(PixelActivity.class)) {
            waitFrame(s,0,1);
            AtomicInteger oldPid=new AtomicInteger();
            s.onActivity(a -> { oldPid.set(a.workerPid); a.restartWith(code); });
            long deadline=System.currentTimeMillis()+20000;
            AtomicBoolean restarted=new AtomicBoolean(false);
            while(System.currentTimeMillis()<deadline) {
                s.onActivity(a -> restarted.set(a.workerPid>0&&a.workerPid!=oldPid.get()&&a.surface.ready));
                if(restarted.get()) break;
                Thread.sleep(50);
            }
            assertTrue("new worker did not become ready",restarted.get());
            waitFrame(s,0,1);
            touch(s,9,81); waitFrame(s,7,2);
        }
    }
    @Test public void incompleteOrMalformedPatchesNeverCommit() {
        PixelFrames f=new PixelFrames();
        try { f.accept("AXDONE\n".getBytes(java.nio.charset.StandardCharsets.US_ASCII)); fail(); } catch(IllegalArgumentException expected) {}
        try { f.accept("AXP1 160 128 159 0 2 1\n0 0 0 0 0 0\n".getBytes(java.nio.charset.StandardCharsets.US_ASCII)); fail(); } catch(IllegalArgumentException expected) {}
        try { f.accept("AXP1 160 128 0 0 1 1\n256 0 0\n".getBytes(java.nio.charset.StandardCharsets.US_ASCII)); fail(); } catch(IllegalArgumentException expected) {}
        assertNull(f.accept("AXP1 160 128 0 0 1 1\n11 18 32\n".getBytes(java.nio.charset.StandardCharsets.US_ASCII)));
        try { f.accept("AXDONE\n".getBytes(java.nio.charset.StandardCharsets.US_ASCII)); fail(); } catch(IllegalArgumentException expected) {}
    }
}
