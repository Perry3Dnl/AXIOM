package nl.perry3d.axiom.ui;
import android.os.Process;
import android.widget.*;
import androidx.test.core.app.*;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import org.junit.*;
import org.junit.runner.RunWith;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicReference;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class CounterTest {
    private String value(ActivityScenario<CounterActivity> s,String tag) {
        AtomicReference<String> result=new AtomicReference<>("");
        s.onActivity(a -> {
            android.view.View v=a.findViewById(R.id.surface).findViewWithTag(tag);
            if(v instanceof TextView) result.set(((TextView)v).getText().toString());
        });
        return result.get();
    }
    private void waitCount(ActivityScenario<CounterActivity> s,String expected) throws Exception {
        long end=System.currentTimeMillis()+15000;
        while(System.currentTimeMillis()<end) {
            AtomicReference<Boolean> running=new AtomicReference<>(false);
            s.onActivity(a -> running.set(((TextView)a.findViewById(R.id.status)).getText().toString().equals("Running")));
            if(running.get()&&value(s,"count").equals(expected)) return;
            Thread.sleep(50);
        }
        AtomicReference<String> status=new AtomicReference<>();
        s.onActivity(a -> status.set(((TextView)a.findViewById(R.id.status)).getText().toString()));
        fail("Expected "+expected+", count="+value(s,"count")+", status="+status.get());
    }
    private void click(ActivityScenario<CounterActivity> s,String tag) {
        s.onActivity(a -> {
            android.view.View v=a.findViewById(R.id.surface).findViewWithTag(tag);
            assertNotNull(v); assertTrue(v.isEnabled()); v.performClick();
        });
    }
    @Test public void actualAxiomCounterIncrementResetAndStopWhileWaiting() throws Exception {
        try(ActivityScenario<CounterActivity> s=ActivityScenario.launch(CounterActivity.class)) {
            s.onActivity(a -> a.findViewById(R.id.start).performClick()); waitCount(s,"0");
            s.onActivity(a -> assertTrue(a.workerPid>0&&a.workerPid!=Process.myPid()));
            for(int i=1;i<=3;i++) { click(s,"increment"); waitCount(s,""+i); }
            click(s,"reset"); waitCount(s,"0");
            s.onActivity(a -> a.findViewById(R.id.stop).performClick());
            s.onActivity(a -> {
                assertEquals("Stopped",((TextView)a.findViewById(R.id.status)).getText().toString());
                assertTrue(a.findViewById(R.id.start).isEnabled());
            });
            s.onActivity(a -> a.findViewById(R.id.start).performClick()); waitCount(s,"0");
            click(s,"increment"); waitCount(s,"1");
        }
    }
    @Test public void alternateAxiomProgramOwnsArithmetic() throws Exception {
        byte[] code;
        try(InputStream in=InstrumentationRegistry.getInstrumentation().getContext().getAssets().open("seven.axiom");
            ByteArrayOutputStream out=new ByteArrayOutputStream()) {
            byte[] b=new byte[4096]; int n; while((n=in.read(b))!=-1) out.write(b,0,n); code=out.toByteArray();
        }
        try(ActivityScenario<CounterActivity> s=ActivityScenario.launch(CounterActivity.class)) {
            s.onActivity(a -> a.startProgram(code)); waitCount(s,"0");
            click(s,"increment"); waitCount(s,"7");
            click(s,"increment"); waitCount(s,"14");
            click(s,"reset"); waitCount(s,"0");
        }
    }
    private byte[] screen(int revision,String text) {
        String s="{\"version\":1,\"session\":\"0123456789abcdef0123456789abcdef\",\"revision\":"+revision+
            ",\"title\":\"Counter\",\"root\":{\"id\":\"increment\",\"kind\":\"button\",\"text\":\""+text+"\",\"enabled\":true}}";
        return s.getBytes(StandardCharsets.UTF_8);
    }
    @Test public void contractRejectsBadFramesAndStaleOrRepeatedCallbacks() throws Exception {
        UiContract c=new UiContract("0123456789abcdef0123456789abcdef");
        UiContract.Snapshot candidate=c.prepare(screen(1,"hé🙂"));
        assertEquals(0,c.revision); // Renderer may fail or abandon the candidate without advancing state.
        c.commit(candidate);
        assertNull(c.activate("absent",1)); assertNull(c.activate("increment",2));
        assertEquals("increment",c.activate("increment",1));
        assertNull(c.activate("increment",1)); assertEquals(2,c.nextSeq);
        c.commit(c.prepare(screen(2,"Next")));
        assertNull(c.activate("increment",1));
        assertEquals("increment",c.activate("increment",2));
        byte[][] malformed={new byte[]{(byte)0xff},screen(3,"bad").clone(),
            new String(screen(3,"x"),StandardCharsets.UTF_8).replace("\"version\":1","\"version\":1,\"version\":1").getBytes(StandardCharsets.UTF_8)};
        malformed[1]="{\"version\":true}".getBytes(StandardCharsets.UTF_8);
        for(byte[] b:malformed) {
            try { c.prepare(b); fail("accepted malformed frame"); } catch(Exception expected) {}
            assertEquals(2,c.revision);
        }
        c.close(); assertNull(c.activate("increment",2));
        try { c.prepare(screen(3,"x")); fail("closed session accepted frame"); } catch(IllegalArgumentException expected) {}
    }
}
