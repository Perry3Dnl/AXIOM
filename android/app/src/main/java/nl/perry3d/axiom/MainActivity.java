package nl.perry3d.axiom;

import android.app.Activity;
import android.content.*;
import android.database.Cursor;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.*;
import android.provider.OpenableColumns;
import android.view.View;
import android.widget.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;

public final class MainActivity extends Activity {
    private static final int PICK=10;
    private static final String[] EXAMPLES={"hello","semantics","input","failure"};
    private final Handler ui=new Handler(Looper.getMainLooper());
    private final ExecutorService io=Executors.newSingleThreadExecutor();
    private TextView status, output, program;
    private EditText input;
    private Spinner examples;
    private Button open, example, run, stop;
    private File selected;
    private ServiceConnection connection;
    private Messenger worker;
    private boolean bound, active, loading;
    private int generation, runId;
    int workerPid; // Instrumentation verifies the engine is in another process.
    private final Runnable timeout=() -> stopRun("Stopped: 30-second limit");
    private final Messenger responses=new Messenger(new Handler(Looper.getMainLooper(),m -> {
        Bundle b=m.getData();
        if(!active || b.getInt("runId")!=runId) return true;
        workerPid=b.getInt("pid");
        if(m.what==EngineService.RUNNING) status.setText("Running");
        if(m.what==EngineService.RESULT) {
            output.setText(b.getString("output",""));
            int result=b.getInt("status",-1);
            String issue=b.getString("issue","");
            endRun(result==0 ? "Finished" : "Failed: "+issue);
        }
        return true;
    }));

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        ScrollView scroll=new ScrollView(this);
        LinearLayout layout=new LinearLayout(this); layout.setOrientation(LinearLayout.VERTICAL);
        int pad=dp(20); layout.setPadding(pad,pad,pad,pad); scroll.addView(layout);
        TextView heading=text("AXIOM Runner",28); heading.setTextColor(Color.rgb(80,223,192)); layout.addView(heading);
        layout.addView(text("Open a program. Run it on your phone.",16));
        layout.addView(text("Engine preview · input, output, randomness and clock",12));
        program=text("No program selected",15); program.setId(R.id.program); layout.addView(program);
        open=button("Open .axiom program",R.id.open,layout);
        examples=new Spinner(this); examples.setId(R.id.examples);
        examples.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,EXAMPLES));
        layout.addView(examples);
        example=button("Load example",R.id.example,layout);
        layout.addView(text("Input · one line per read",14));
        input=new EditText(this); input.setId(R.id.input); input.setMinLines(2); input.setMaxLines(5);
        input.setGravity(android.view.Gravity.TOP); input.setInputType(0x00020001);
        input.setHint("Optional input, supplied before running");
        input.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(32768)});
        layout.addView(input);
        run=button("Run selected program",R.id.run,layout);
        stop=button("Stop",R.id.stop,layout);
        status=text("Ready",16); status.setId(R.id.status); layout.addView(status);
        layout.addView(text("Output",14));
        output=text("",14); output.setId(R.id.output); output.setMinLines(7);
        output.setTypeface(Typeface.MONOSPACE); output.setTextIsSelectable(true);
        layout.addView(output);
        layout.addView(text("Limits: 4 MiB program · 64 KiB input · 256 KiB output · 30 seconds. File, network, DHMP and screen devices are unavailable in this preview.",12));
        scroll.setOnApplyWindowInsetsListener((v,insets) -> {
            layout.setPadding(pad,pad+insets.getSystemWindowInsetTop(),pad,pad+insets.getSystemWindowInsetBottom());
            return insets;
        });
        setContentView(scroll);
        open.setOnClickListener(v -> {
            Intent pick=new Intent(Intent.ACTION_OPEN_DOCUMENT);
            pick.addCategory(Intent.CATEGORY_OPENABLE); pick.setType("*/*");
            startActivityForResult(pick,PICK);
        });
        example.setOnClickListener(v -> loadExample(EXAMPLES[examples.getSelectedItemPosition()]));
        run.setOnClickListener(v -> startRun());
        stop.setOnClickListener(v -> stopRun("Stopped"));
        controls();
        acceptIntent(getIntent());
    }
    private int dp(int x) { return (int)(x*getResources().getDisplayMetrics().density+0.5f); }
    private TextView text(String value,int size) {
        TextView v=new TextView(this); v.setText(value); v.setTextSize(size); v.setTextColor(Color.rgb(225,233,245));
        v.setPadding(0,dp(8),0,dp(8)); return v;
    }
    private Button button(String label,int id,LinearLayout parent) {
        Button b=new Button(this); b.setText(label); b.setId(id); parent.addView(b); return b;
    }
    private void controls() {
        open.setEnabled(!active&&!loading); example.setEnabled(!active&&!loading);
        examples.setEnabled(!active&&!loading); run.setEnabled(selected!=null&&!active&&!loading);
        stop.setEnabled(active); input.setEnabled(!active&&!loading);
    }
    @Override protected void onNewIntent(Intent intent) { super.onNewIntent(intent); setIntent(intent); acceptIntent(intent); }
    private void acceptIntent(Intent intent) {
        if(Intent.ACTION_VIEW.equals(intent.getAction()) && intent.getData()!=null && !active&&!loading)
            loadDocument(intent.getData());
    }
    @Override protected void onActivityResult(int request,int result,Intent data) {
        super.onActivityResult(request,result,data);
        if(request==PICK && result==RESULT_OK && data!=null && data.getData()!=null) loadDocument(data.getData());
    }
    void loadExample(String name) { // Same loading path as documents; used by hosted acceptance tests.
        if(active||loading) return;
        importProgram(name+".axiom",() -> getAssets().open("programs/"+name+".axiom"));
    }
    private interface Source { InputStream open() throws IOException; }
    private void loadDocument(Uri uri) {
        if(!"content".equals(uri.getScheme())) { status.setText("Choose a document from the file picker"); return; }
        // Querying a third-party document provider also runs off the UI thread.
        importProgram(null,() -> getContentResolver().openInputStream(uri),uri);
    }
    private void importProgram(String name,Source source) { importProgram(name,source,null); }
    private void importProgram(String name,Source source,Uri uri) {
        if(active||loading) return;
        loading=true; controls(); status.setText("Loading");
        final int ticket=++generation;
        io.execute(() -> {
            File file=null; String display=name;
            try {
                if(uri!=null) {
                    try(Cursor c=getContentResolver().query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)) {
                        if(c!=null && c.moveToFirst()) display=c.getString(0);
                    }
                }
                if(display==null || !display.toLowerCase(java.util.Locale.ROOT).endsWith(".axiom"))
                    throw new IOException("Choose a .axiom bytecode program");
                if(display.length()>200) display=display.substring(0,190)+".axiom";
                file=File.createTempFile("program-",".axiom",getCacheDir());
                try(InputStream stream=source.open(); OutputStream dest=new FileOutputStream(file)) {
                    if(stream==null) throw new IOException("Document could not be opened");
                    byte[] bytes=new byte[8192]; int n,total=0;
                    while((n=stream.read(bytes))!=-1) {
                        total+=n; if(total>4*1024*1024) throw new IOException("Program exceeds 4 MiB");
                        dest.write(bytes,0,n);
                    }
                }
                final File ready=file; final String label=display;
                ui.post(() -> {
                    if(ticket!=generation || isDestroyed()) { ready.delete(); return; }
                    if(selected!=null) selected.delete();
                    selected=ready; loading=false; program.setText(label); status.setText("Ready"); output.setText(""); controls();
                });
            } catch(Exception error) {
                if(file!=null) file.delete();
                final String message=error.getMessage();
                ui.post(() -> { if(ticket==generation && !isDestroyed()) { loading=false; status.setText("Open failed: "+message); controls(); } });
            }
        });
    }
    private void startRun() {
        if(active||loading||selected==null) return;
        final String text=input.getText().toString();
        if(text.getBytes(StandardCharsets.UTF_8).length>64*1024) { status.setText("Input exceeds 64 KiB"); return; }
        active=true; ++runId; workerPid=0; output.setText(""); status.setText("Starting"); controls();
        final int id=runId;
        connection=new ServiceConnection() {
            @Override public void onServiceConnected(ComponentName name,IBinder binder) {
                if(!active || runId!=id) return;
                worker=new Messenger(binder);
                try(ParcelFileDescriptor fd=ParcelFileDescriptor.open(selected,ParcelFileDescriptor.MODE_READ_ONLY)) {
                    Message m=Message.obtain(null,EngineService.RUN); m.replyTo=responses;
                    Bundle b=new Bundle(); b.putParcelable("program",fd); b.putString("input",text); b.putInt("runId",id);
                    m.setData(b); worker.send(m);
                } catch(IOException|RemoteException error) { endRun("Failed: "+error.getMessage()); }
            }
            @Override public void onServiceDisconnected(ComponentName name) { if(active&&runId==id) endRun("Engine stopped unexpectedly"); }
            @Override public void onNullBinding(ComponentName name) { if(active&&runId==id) endRun("Engine unavailable"); }
            @Override public void onBindingDied(ComponentName name) { if(active&&runId==id) endRun("Engine disconnected"); }
        };
        try {
            bound=bindService(new Intent(this,EngineService.class),connection,Context.BIND_AUTO_CREATE);
            if(!bound) endRun("Engine unavailable");
            else ui.postDelayed(timeout,30000);
        } catch(RuntimeException error) { endRun("Failed: "+error.getMessage()); }
    }
    private void stopRun(String message) {
        if(!active) return;
        if(worker!=null) try { worker.send(Message.obtain(null,EngineService.CANCEL)); } catch(RemoteException ignored) {}
        endRun(message);
    }
    private void endRun(String message) {
        active=false; ui.removeCallbacks(timeout); worker=null;
        if(bound && connection!=null) { unbindService(connection); bound=false; }
        connection=null; status.setText(message); controls();
    }
    @Override protected void onDestroy() {
        ++generation;
        stopRun("Stopped"); io.shutdownNow();
        if(selected!=null) selected.delete();
        super.onDestroy();
    }
}
