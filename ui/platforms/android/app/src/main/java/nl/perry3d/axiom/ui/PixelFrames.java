package nl.perry3d.axiom.ui;
import android.graphics.Bitmap;
import java.nio.charset.StandardCharsets;
import java.util.BitSet;

/** Bounded framebuffer transport decoder. It has no widgets, fonts or hit testing. */
final class PixelFrames {
    static final int WIDTH=160, HEIGHT=128;
    private int[] front, back;
    private Bitmap bitmap;
    private final BitSet covered=new BitSet(WIDTH*HEIGHT);
    private int patches, pixels;
    int committedPixels, committedPatches;
    private static void check(boolean ok) { if(!ok) throw new IllegalArgumentException("Invalid pixel frame"); }
    private static int number(String s,int max) {
        check(s.matches("0|[1-9][0-9]{0,5}"));
        int n=Integer.parseInt(s); check(n<=max); return n;
    }
    Bitmap accept(byte[] bytes) {
        check(bytes!=null&&bytes.length<=65536);
        for(byte b:bytes) check(b>=0);
        String text=new String(bytes,StandardCharsets.US_ASCII);
        if(text.equals("AXDONE\n")) {
            check(front!=null||covered.cardinality()==WIDTH*HEIGHT);
            if(back!=null) {
                bitmap=Bitmap.createBitmap(back,WIDTH,HEIGHT,Bitmap.Config.ARGB_8888);
                front=back; back=null;
            }
            committedPixels=pixels; committedPatches=patches;
            pixels=patches=0; covered.clear();
            return bitmap;
        }
        String[] parts=text.trim().split("\\s+");
        check(parts.length>=7&&parts[0].equals("AXP1"));
        int w=number(parts[1],256),h=number(parts[2],256);
        int x=number(parts[3],256),y=number(parts[4],256);
        int pw=number(parts[5],256),ph=number(parts[6],256);
        check(w==WIDTH&&h==HEIGHT&&pw>0&&ph>0&&x+pw<=w&&y+ph<=h);
        check(parts.length==7+pw*ph*3&&patches<256&&pixels+pw*ph<=w*h);
        // Parse and validate a patch before changing the pending buffer.
        int[] patch=new int[pw*ph]; int at=7;
        for(int i=0;i<patch.length;i++) {
            int r=number(parts[at++],255),g=number(parts[at++],255),b=number(parts[at++],255);
            patch[i]=0xff000000|(r<<16)|(g<<8)|b;
        }
        if(back==null) back=front==null?new int[w*h]:front.clone();
        for(int row=0;row<ph;row++) {
            int start=(y+row)*w+x;
            System.arraycopy(patch,row*pw,back,start,pw);
            covered.set(start,start+pw);
        }
        patches++; pixels+=pw*ph;
        return null;
    }
}
