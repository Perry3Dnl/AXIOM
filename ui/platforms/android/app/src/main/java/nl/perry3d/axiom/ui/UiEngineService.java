package nl.perry3d.axiom.ui;
import android.app.Service;
import android.content.Intent;
import android.os.*;
import android.os.Process;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;

public final class UiEngineService extends Service {
    static final int RUN=1, FRAME=2, ACK=3, ACTIVATE=4, DONE=5, CANCEL=6;
    private Bridge bridge;
    private final Messenger endpoint=new Messenger(new Handler(Looper.getMainLooper(),m -> {
        if(m.what==CANCEL) { Process.killProcess(Process.myPid()); return true; }
        if(m.what==RUN && bridge==null) {
            byte[] code=m.getData().getByteArray("code");
            String session=m.getData().getString("session","");
            if(code==null||code.length>65536||!session.matches("[0-9a-f]{32}")) return true;
            bridge=new Bridge(m.replyTo,m.getData().getInt("run"),session);
            new Thread(null,() -> {
                int status=-1;
                try { status=UiNative.run(code,bridge); } catch(Throwable ignored) {}
                bridge.send(DONE,null,status);
            },"AXIOM UI",8*1024*1024).start();
        } else if(bridge!=null && m.getData().getInt("run")==bridge.run) {
            if(m.what==ACK) {
                if(bridge.waitingAck && bridge.acks.offer(Boolean.TRUE)) bridge.eventAllowed=true;
            } else if(m.what==ACTIVATE && bridge.eventAllowed) {
                String target=m.getData().getString("target","");
                if(target.matches("[A-Za-z][A-Za-z0-9_-]{0,63}") && bridge.inputs.offer(target)) bridge.eventAllowed=false;
            }
        }
        return true;
    }));
    final class Bridge {
        final Messenger client;
        final int run;
        final BlockingQueue<String> inputs=new ArrayBlockingQueue<>(1);
        final BlockingQueue<Boolean> acks=new ArrayBlockingQueue<>(1);
        volatile boolean waitingAck, eventAllowed;
        Bridge(Messenger client,int run,String token) { this.client=client; this.run=run; inputs.add(token); }
        boolean send(int what,byte[] frame,int status) {
            Message m=Message.obtain(null,what); Bundle b=new Bundle();
            b.putInt("run",run); b.putInt("pid",Process.myPid()); b.putInt("status",status);
            if(frame!=null) b.putByteArray("frame",frame); m.setData(b);
            try { client.send(m); return true; } catch(RemoteException e) { return false; }
        }
        // Called synchronously by the native engine thread; UI remains on its main thread.
        public boolean present(byte[] frame) {
            eventAllowed=false; waitingAck=true;
            if(!send(FRAME,frame,0)) return false;
            try { return Boolean.TRUE.equals(acks.poll(10,TimeUnit.SECONDS)); }
            catch(InterruptedException e) { Thread.currentThread().interrupt(); return false; }
            finally { waitingAck=false; }
        }
        public byte[] read() {
            try { return inputs.take().getBytes(StandardCharsets.UTF_8); }
            catch(InterruptedException e) { Thread.currentThread().interrupt(); return null; }
        }
    }
    @Override public IBinder onBind(Intent intent) { return endpoint.getBinder(); }
    @Override public boolean onUnbind(Intent intent) { Process.killProcess(Process.myPid()); return false; }
}
