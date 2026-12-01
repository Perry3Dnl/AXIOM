package nl.perry3d.axiom;
import android.app.Service;
import android.content.Intent;
import android.os.*;
import android.os.Process;
import java.io.*;
import java.nio.charset.StandardCharsets;

public final class EngineService extends Service {
    static final int RUN=1, RUNNING=2, RESULT=3, CANCEL=4;
    private boolean busy;
    private final Messenger endpoint=new Messenger(new Handler(Looper.getMainLooper(), message -> {
        if(message.what==CANCEL) { Process.killProcess(Process.myPid()); return true; }
        if(message.what!=RUN) return false;
        Bundle b=message.getData();
        b.setClassLoader(ParcelFileDescriptor.class.getClassLoader());
        ParcelFileDescriptor fd=b.getParcelable("program");
        if(fd==null) return true;
        if(busy) { try { fd.close(); } catch(IOException ignored) {} return true; }
        busy=true;
        Messenger reply=message.replyTo;
        int id=b.getInt("runId");
        String input=b.getString("input","");
        send(reply,RUNNING,id,0,"","",Process.myPid());
        new Thread(null,() -> {
            int status=-1; String output="", issue="";
            try (InputStream stream=new ParcelFileDescriptor.AutoCloseInputStream(fd)) {
                ByteArrayOutputStream bytes=new ByteArrayOutputStream();
                byte[] chunk=new byte[8192]; int n;
                while((n=stream.read(chunk))!=-1) {
                    if(bytes.size()+n>4*1024*1024) throw new IOException("Program exceeds 4 MiB");
                    bytes.write(chunk,0,n);
                }
                byte[] text=input.getBytes(StandardCharsets.UTF_8);
                if(text.length>64*1024) throw new IOException("Input exceeds 64 KiB");
                NativeEngine.Result r=NativeEngine.run(bytes.toByteArray(),text);
                if(r==null) throw new IOException("Engine allocation failed");
                status=r.status; output=r.output; issue=r.issue;
            } catch(Throwable failure) { issue=failure.toString(); }
            send(reply,RESULT,id,status,output,issue,Process.myPid());
        },"AXIOM run",8*1024*1024).start();
        return true;
    }));
    private static void send(Messenger reply,int what,int id,int status,String output,String issue,int pid) {
        if(reply==null) return;
        Message m=Message.obtain(null,what); Bundle b=new Bundle();
        b.putInt("runId",id); b.putInt("status",status); b.putInt("pid",pid);
        b.putString("output",output); b.putString("issue",issue); m.setData(b);
        try { reply.send(m); } catch(RemoteException ignored) {}
    }
    @Override public IBinder onBind(Intent intent) { return endpoint.getBinder(); }
    @Override public boolean onUnbind(Intent intent) { Process.killProcess(Process.myPid()); return false; }
}
