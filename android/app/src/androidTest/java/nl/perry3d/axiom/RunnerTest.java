package nl.perry3d.axiom;
import android.app.*;
import android.content.*;
import android.net.Uri;
import android.os.Process;
import android.widget.*;
import androidx.test.core.app.*;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import org.junit.*;
import org.junit.runner.RunWith;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicReference;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class RunnerTest {
    private byte[] asset(String name) throws Exception {
        try(InputStream in=ApplicationProvider.getApplicationContext().getAssets().open("programs/"+name+".axiom")) {
            ByteArrayOutputStream out=new ByteArrayOutputStream(); byte[] b=new byte[4096]; int n;
            while((n=in.read(b))!=-1) out.write(b,0,n);
            return out.toByteArray();
        }
    }
    @Test public void actualInterpreterSemantics() throws Exception {
        NativeEngine.Result r=NativeEngine.run(asset("semantics"),new byte[0]);
        assertNotNull(r); assertEquals(r.issue,0,r.status);
        assertEquals("1234567890123456789012345678907\n1/2\n55\n50\n6\n3\ncaught\nbudget\n",r.output);
        r=NativeEngine.run(asset("failure"),new byte[0]);
        assertTrue(r.status!=0); assertEquals("!Expected",r.issue);
        r=NativeEngine.run(new byte[]{1,2,3},new byte[0]); assertTrue(r.status!=0);
        r=NativeEngine.run(asset("hello"),new byte[0]); assertEquals(0,r.status);
        assertTrue(r.output.contains("AXIOM"));
    }
    private String value(ActivityScenario<MainActivity> s,int id) {
        AtomicReference<String> v=new AtomicReference<>();
        s.onActivity(a -> v.set(((TextView)a.findViewById(id)).getText().toString())); return v.get();
    }
    private void waitFor(ActivityScenario<MainActivity> s,String prefix) throws Exception {
        long end=System.currentTimeMillis()+15000;
        while(System.currentTimeMillis()<end) {
            if(value(s,R.id.status).startsWith(prefix)) return;
            Thread.sleep(50);
        }
        fail("Expected "+prefix+", observed "+value(s,R.id.status)+": "+value(s,R.id.output));
    }
    private ActivityScenario<MainActivity> document(String name) {
        Context c=ApplicationProvider.getApplicationContext();
        Intent intent=new Intent(Intent.ACTION_VIEW,Uri.parse("content://nl.perry3d.axiom.test.fixtures/"+name+".axiom"),c,MainActivity.class);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK|Intent.FLAG_GRANT_READ_URI_PERMISSION);
        return ActivityScenario.launch(intent);
    }
    private void click(ActivityScenario<MainActivity> s,int id) { s.onActivity(a -> a.findViewById(id).performClick()); }
    @Test public void openDocumentAndInput() throws Exception {
        try(ActivityScenario<MainActivity> s=document("input")) {
            waitFor(s,"Ready"); assertEquals("input.axiom",value(s,R.id.program));
            s.onActivity(a -> ((EditText)a.findViewById(R.id.input)).setText("Android ✓\n"));
            click(s,R.id.run); waitFor(s,"Finished");
            assertTrue(value(s,R.id.output).contains("Android ✓"));
            s.onActivity(a -> assertTrue(a.workerPid>0 && a.workerPid!=Process.myPid()));
        }
    }
    @Test public void invalidDocumentFails() throws Exception {
        try(ActivityScenario<MainActivity> s=document("invalid")) {
            waitFor(s,"Ready"); click(s,R.id.run); waitFor(s,"Failed:");
        }
    }
    @Test public void stopNativeWorkThenRunAgain() throws Exception {
        try(ActivityScenario<MainActivity> s=document("long")) {
            waitFor(s,"Ready"); click(s,R.id.run); waitFor(s,"Running");
            Thread.sleep(300); click(s,R.id.stop); waitFor(s,"Stopped");
            s.onActivity(a -> a.loadExample("hello")); waitFor(s,"Ready");
            click(s,R.id.run); waitFor(s,"Finished");
            assertTrue(value(s,R.id.output).contains("AXIOM"));
        }
    }
    @Test public void pickerUsesSystemDocumentIntent() throws Exception {
        Instrumentation inst=InstrumentationRegistry.getInstrumentation();
        IntentFilter filter=new IntentFilter(Intent.ACTION_OPEN_DOCUMENT);
        filter.addCategory(Intent.CATEGORY_OPENABLE);
        filter.addDataType("*/*");
        Instrumentation.ActivityMonitor monitor=inst.addMonitor(filter,
            new Instrumentation.ActivityResult(Activity.RESULT_CANCELED,null),true);
        try(ActivityScenario<MainActivity> s=ActivityScenario.launch(MainActivity.class)) {
            click(s,R.id.open); inst.waitForIdleSync(); assertEquals(1,monitor.getHits());
        } finally { inst.removeMonitor(monitor); }
    }
}
