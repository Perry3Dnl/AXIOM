package nl.perry3d.axiom;
import android.content.*;
import android.content.res.AssetManager;
import android.database.*;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.*;
import java.util.Set;

/** Only installed in the emulator's test APK, never in AXIOM Runner. */
public final class FixtureProvider extends ContentProvider {
    private static final Set<String> ALLOWED=new java.util.HashSet<>(java.util.Arrays.asList("hello.axiom","input.axiom","long.axiom","invalid.axiom"));
    @Override public boolean onCreate() { return true; }
    private String name(Uri uri) {
        String n=uri.getLastPathSegment();
        if(!ALLOWED.contains(n==null?"":n)) throw new IllegalArgumentException("Unknown fixture");
        return n;
    }
    @Override public Cursor query(Uri uri,String[] projection,String selection,String[] args,String sort) {
        MatrixCursor c=new MatrixCursor(new String[]{OpenableColumns.DISPLAY_NAME});
        c.addRow(new Object[]{name(uri)}); return c;
    }
    @Override public String getType(Uri uri) { name(uri); return "application/x-axiom"; }
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode) throws FileNotFoundException {
        String n=name(uri);
        if(!"r".equals(mode)) throw new FileNotFoundException("Read only");
        try {
            AssetManager assets=(n.equals("long.axiom")||n.equals("invalid.axiom"))
                ? getContext().getAssets() : getContext().createPackageContext("nl.perry3d.axiom",0).getAssets();
            InputStream source=assets.open("programs/"+n);
            ParcelFileDescriptor[] pipe=ParcelFileDescriptor.createPipe();
            new Thread(() -> {
                try(InputStream in=source; OutputStream out=new ParcelFileDescriptor.AutoCloseOutputStream(pipe[1])) {
                    byte[] bytes=new byte[4096]; int k;
                    while((k=in.read(bytes))!=-1) out.write(bytes,0,k);
                } catch(IOException ignored) {}
            }).start();
            return pipe[0];
        } catch(Exception e) { throw new FileNotFoundException(e.toString()); }
    }
    @Override public Uri insert(Uri u,ContentValues v) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri u,String s,String[] a) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri u,ContentValues v,String s,String[] a) { throw new UnsupportedOperationException(); }
}
