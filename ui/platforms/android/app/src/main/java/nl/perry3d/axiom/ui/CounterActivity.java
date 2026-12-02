package nl.perry3d.axiom.ui;
import android.app.Activity;
import android.content.*;
import android.graphics.Color;
import android.os.*;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.security.SecureRandom;
import java.util.*;

public final class CounterActivity extends Activity {
    private final Handler ui=new Handler(Looper.getMainLooper());
    private LinearLayout surface;
    private TextView status, title;
    private Button start, stop;
    private ServiceConnection connection;
    private Messenger worker;
    private UiContract contract;
    private boolean bound, active;
    private int run;
    int workerPid;
    private final List<Button> controls=new ArrayList<>();
    private final Runnable timeout=() -> stopRun("Stopped: response timeout");
    private final Messenger replies=new Messenger(new Handler(Looper.getMainLooper(),m -> {
        if(!active||m.getData().getInt("run")!=run) return true;
        workerPid=m.getData().getInt("pid");
        if(m.what==UiEngineService.FRAME) render(m.getData().getByteArray("frame"));
        else if(m.what==UiEngineService.DONE) stopRun("Program ended: "+m.getData().getInt("status"));
        return true;
    }));
    private int dp(int n) { return (int)(n*getResources().getDisplayMetrics().density+0.5f); }
    private TextView label(String text,int size) {
        TextView v=new TextView(this); v.setText(text); v.setTextSize(size); v.setTextColor(Color.rgb(226,235,246));
        v.setPadding(0,dp(8),0,dp(8)); return v;
    }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout page=new LinearLayout(this); page.setOrientation(LinearLayout.VERTICAL);
        int p=dp(20); page.setPadding(p,p,p,p);
        page.addView(label("AXIOM UI · Counter",26));
        page.addView(label("AXIOM owns the screen and counter. Android draws native controls.",14));
        start=new Button(this); start.setId(R.id.start); start.setText("Start AXIOM counter"); page.addView(start);
        stop=new Button(this); stop.setId(R.id.stop); stop.setText("Stop"); stop.setEnabled(false); page.addView(stop);
        status=label("Ready",14); status.setId(R.id.status); page.addView(status);
        title=label("",20); page.addView(title);
        surface=new LinearLayout(this); surface.setOrientation(LinearLayout.VERTICAL); surface.setId(R.id.surface); page.addView(surface);
        ScrollView scroll=new ScrollView(this); scroll.addView(page);
        scroll.setOnApplyWindowInsetsListener((v,insets) -> {
            page.setPadding(p,p+insets.getSystemWindowInsetTop(),p,p+insets.getSystemWindowInsetBottom()); return insets;
        });
        setContentView(scroll);
        start.setOnClickListener(v -> {
            try { startProgram(asset("counter.axiom")); } catch(IOException e) { status.setText(e.toString()); }
        });
        stop.setOnClickListener(v -> stopRun("Stopped"));
    }
    private byte[] asset(String name) throws IOException {
        try(InputStream in=getAssets().open(name); ByteArrayOutputStream out=new ByteArrayOutputStream()) {
            byte[] b=new byte[4096]; int n;
            while((n=in.read(b))!=-1) { if(out.size()+n>65536) throw new IOException("Program limit"); out.write(b,0,n); }
            return out.toByteArray();
        }
    }
    void startProgram(byte[] code) {
        if(active) return;
        byte[] random=new byte[16]; new SecureRandom().nextBytes(random); StringBuilder token=new StringBuilder();
        for(byte b:random) token.append(String.format(Locale.ROOT,"%02x",b&255));
        contract=new UiContract(token.toString()); active=true; ++run; workerPid=0;
        start.setEnabled(false); stop.setEnabled(true); status.setText("Starting"); surface.removeAllViews(); controls.clear(); title.setText("");
        final int id=run;
        connection=new ServiceConnection() {
            @Override public void onServiceConnected(ComponentName n,IBinder binder) {
                if(!active||run!=id) return;
                worker=new Messenger(binder);
                Message m=Message.obtain(null,UiEngineService.RUN); Bundle b=new Bundle();
                b.putByteArray("code",code); b.putString("session",contract.token); b.putInt("run",id);
                m.setData(b); m.replyTo=replies;
                try { worker.send(m); } catch(RemoteException e) { stopRun("Engine unavailable"); }
            }
            @Override public void onServiceDisconnected(ComponentName n) { if(active&&run==id) stopRun("Engine disconnected"); }
            @Override public void onNullBinding(ComponentName n) { if(active&&run==id) stopRun("Engine unavailable"); }
            @Override public void onBindingDied(ComponentName n) { if(active&&run==id) stopRun("Engine disconnected"); }
        };
        try {
            bound=bindService(new Intent(this,UiEngineService.class),connection,BIND_AUTO_CREATE);
            if(!bound) stopRun("Engine unavailable"); else deadline();
        } catch(RuntimeException e) { stopRun("Engine unavailable"); }
    }
    private void deadline() { ui.removeCallbacks(timeout); ui.postDelayed(timeout,10000); }
    private void send(int what,String target) throws RemoteException {
        Message m=Message.obtain(null,what); Bundle b=new Bundle(); b.putInt("run",run);
        if(target!=null) b.putString("target",target); m.setData(b); worker.send(m);
    }
    private View widget(UiContract.Node n,long revision,List<Button> fresh) {
        View view;
        if(n.kind.equals("text")) view=label(n.text,22);
        else if(n.kind.equals("button")) {
            Button b=new Button(this); b.setText(n.text); b.setEnabled(n.enabled); fresh.add(b);
            b.setOnClickListener(v -> {
                if(!active) return;
                String target=contract.activate(n.id,revision);
                if(target==null) return;
                for(Button control:controls) control.setEnabled(false);
                status.setText("Updating"); deadline();
                try { send(UiEngineService.ACTIVATE,target); } catch(RemoteException e) { stopRun("Engine unavailable"); }
            });
            view=b;
        } else {
            LinearLayout children=new LinearLayout(this);
            children.setOrientation(n.kind.equals("row")?LinearLayout.HORIZONTAL:LinearLayout.VERTICAL);
            for(UiContract.Node child:n.children) children.addView(widget(child,revision,fresh));
            if(n.kind.equals("scroll")) { ScrollView scroll=new ScrollView(this); scroll.addView(children); view=scroll; }
            else view=children;
        }
        view.setTag(n.id); return view;
    }
    private void render(byte[] frame) {
        try {
            UiContract.Snapshot candidate=contract.prepare(frame);
            List<Button> fresh=new ArrayList<>();
            View root=widget(candidate.root,candidate.revision,fresh); // Construct all widgets before replacing the screen.
            surface.removeAllViews(); surface.addView(root);
            contract.commit(candidate); controls.clear(); controls.addAll(fresh);
            title.setText(candidate.title); status.setText("Running"); ui.removeCallbacks(timeout);
            send(UiEngineService.ACK,null);
        } catch(Exception failure) { stopRun("UI rejected: "+failure.getMessage()); }
    }
    private void stopRun(String message) {
        if(!active) return;
        active=false; ui.removeCallbacks(timeout);
        if(contract!=null) contract.close();
        if(worker!=null) try { send(UiEngineService.CANCEL,null); } catch(RemoteException ignored) {}
        worker=null;
        if(bound&&connection!=null) { unbindService(connection); bound=false; }
        connection=null; for(Button b:controls) b.setEnabled(false);
        start.setEnabled(true); stop.setEnabled(false); status.setText(message);
    }
    @Override protected void onStop() { stopRun("Stopped"); super.onStop(); }
    @Override protected void onDestroy() { stopRun("Stopped"); super.onDestroy(); }
}
