package nl.perry3d.axiom.ui;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.*;
import android.graphics.Bitmap;
import android.os.*;
import java.io.*;

/** Android entry point/device bridge. All normal visible UI pixels come from AXIOM. */
public class PixelActivity extends Activity {
    private final Handler ui=new Handler(Looper.getMainLooper());
    PixelSurface surface;
    PixelFrames frames;
    int committedFrames, lastChangedPixels, workerPid;
    String lastError="";
    private byte[] program;
    protected boolean labMode() { return false; }
    protected String programAsset() { return "pixels.axiom"; }
    final FrameTiming timing=new FrameTiming();
    private int pendingX=-1,pendingY=-1;
    private final Runnable pulse=() -> {
        if(!active||worker==null||!surface.ready||!labMode()) return;
        surface.ready=false; deadline();
        Message m=Message.obtain(null,PixelEngineService.TICK); Bundle b=new Bundle();
        b.putInt("run",run); b.putInt("x",pendingX); b.putInt("y",pendingY);
        b.putInt("fps",timing.fps); b.putInt("ms",timing.responseMs);
        pendingX=pendingY=-1; m.setData(b); timing.sent(SystemClock.elapsedRealtimeNanos());
        try { worker.send(m); } catch(RemoteException e) { fail("Engine unavailable"); }
    };
    private int run;
    private boolean active,bound,started;
    private Messenger worker;
    private ServiceConnection connection;
    private final Runnable timeout=() -> fail("AXIOM display response timeout");
    private final Messenger replies=new Messenger(new Handler(Looper.getMainLooper(),m -> {
        if(!active||m.getData().getInt("run")!=run) return true;
        workerPid=m.getData().getInt("pid");
        if(m.what==PixelEngineService.FRAME) {
            try {
                Bitmap complete=frames.accept(m.getData().getByteArray("frame"));
                if(complete!=null) {
                    surface.image=complete; surface.ready=true;
                    surface.frameSerial=committedFrames+1; surface.invalidate();
                    committedFrames++; lastChangedPixels=frames.committedPixels;
                    ui.removeCallbacks(timeout);
                } else deadline();
                Message ack=Message.obtain(null,PixelEngineService.ACK); Bundle b=new Bundle();
                b.putInt("run",run); b.putBoolean("ready",complete!=null); ack.setData(b); worker.send(ack);
            } catch(Exception error) { fail(error.toString()); }
        } else if(m.what==PixelEngineService.DONE) fail("AXIOM program ended (status "+m.getData().getInt("status")+")");
        return true;
    }));
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        surface=new PixelSurface(this); setContentView(surface);
        surface.continuousInput=labMode();
        surface.presented=() -> {
            if(active&&labMode()) {
                timing.presented(SystemClock.elapsedRealtimeNanos());
                surface.postOnAnimation(pulse);
            }
        };
        surface.pointer=(x,y) -> {
            if(labMode()) { pendingX=x; pendingY=y; return; }
            if(!active||worker==null) return;
            deadline();
            Message m=Message.obtain(null,PixelEngineService.POINTER); Bundle b=new Bundle();
            b.putInt("run",run); b.putInt("x",x); b.putInt("y",y); m.setData(b);
            try { worker.send(m); } catch(RemoteException e) { fail("Engine unavailable"); }
        };
        try(InputStream in=getAssets().open(programAsset()); ByteArrayOutputStream out=new ByteArrayOutputStream()) {
            byte[] b=new byte[4096]; int n;
            while((n=in.read(b))!=-1) { if(out.size()+n>65536) throw new IOException("Program limit"); out.write(b,0,n); }
            program=out.toByteArray();
        } catch(IOException e) { fail(e.toString()); }
    }
    @Override protected void onStart() { super.onStart(); started=true; if(!active&&program!=null) start(); }
    private void deadline() { ui.removeCallbacks(timeout); ui.postDelayed(timeout,labMode()?30000:10000); }
    private void start() {
        if(!started||active) return;
        lastError=""; active=true; ++run; workerPid=0; committedFrames=0; lastChangedPixels=0;
        frames=new PixelFrames(); surface.ready=false; surface.frameSerial=0; surface.drawnSerial=0;
        timing.reset(); pendingX=pendingY=-1; final int id=run;
        connection=new ServiceConnection() {
            @Override public void onServiceConnected(ComponentName n,IBinder binder) {
                if(!active||run!=id) return;
                worker=new Messenger(binder);
                Message m=Message.obtain(null,PixelEngineService.RUN); Bundle b=new Bundle();
                b.putInt("run",run); b.putByteArray("code",program); m.setData(b); m.replyTo=replies;
                try { worker.send(m); } catch(RemoteException e) { fail("Engine unavailable"); }
            }
            @Override public void onServiceDisconnected(ComponentName n) { if(active&&run==id) fail("Engine disconnected"); }
            @Override public void onNullBinding(ComponentName n) { if(active&&run==id) fail("Engine unavailable"); }
            @Override public void onBindingDied(ComponentName n) { if(active&&run==id) fail("Engine disconnected"); }
        };
        try {
            bound=bindService(new Intent(this,PixelEngineService.class),connection,BIND_AUTO_CREATE);
            if(!bound) fail("Engine unavailable"); else deadline();
        } catch(RuntimeException e) { fail(e.toString()); }
    }
    private void stop() {
        active=false; surface.ready=false; ui.removeCallbacks(timeout); surface.removeCallbacks(pulse);
        if(worker!=null) try { worker.send(Message.obtain(null,PixelEngineService.CANCEL)); } catch(RemoteException ignored) {}
        worker=null;
        if(bound&&connection!=null) { unbindService(connection); bound=false; }
        connection=null;
    }
    private void fail(String message) {
        lastError=message;
        android.util.Log.e("AXIOM-Pixels",message);
        stop();
        if(!isFinishing()&&!isDestroyed()) new AlertDialog.Builder(this).setTitle("AXIOM display").setMessage(message).setPositiveButton("Close",(d,w) -> finish()).show();
    }
    void restartWith(byte[] code) {
        stop(); program=code;
        ui.postDelayed(() -> { if(started&&!active) start(); },150);
    }
    @Override protected void onStop() { started=false; stop(); super.onStop(); }
    @Override protected void onDestroy() { stop(); super.onDestroy(); }
}
