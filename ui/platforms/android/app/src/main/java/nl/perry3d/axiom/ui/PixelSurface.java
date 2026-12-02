package nl.perry3d.axiom.ui;
import android.content.Context;
import android.graphics.*;
import android.view.*;

/** Pixel presentation and inverse presentation transform only; no AXIOM UI drawing logic. */
final class PixelSurface extends View {
    interface Pointer { void release(int x,int y); }
    private final Paint copy=new Paint();
    private final Rect source=new Rect(0,0,PixelFrames.WIDTH,PixelFrames.HEIGHT);
    private final RectF destination=new RectF();
    Bitmap image;
    boolean ready;
    Pointer pointer;
    PixelSurface(Context context) {
        super(context); copy.setFilterBitmap(false); copy.setAntiAlias(false);
        setContentDescription("AXIOM pixel surface"); setFocusable(true);
    }
    private void transform() {
        float scale=Math.min(getWidth()/(float)PixelFrames.WIDTH,getHeight()/(float)PixelFrames.HEIGHT);
        float w=PixelFrames.WIDTH*scale,h=PixelFrames.HEIGHT*scale;
        destination.set((getWidth()-w)/2,(getHeight()-h)/2,(getWidth()+w)/2,(getHeight()+h)/2);
    }
    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas); transform();
        if(image!=null) canvas.drawBitmap(image,source,destination,copy);
    }
    @Override public boolean onTouchEvent(MotionEvent event) {
        if(event.getActionMasked()==MotionEvent.ACTION_UP) {
            performClick(); transform();
            if(ready&&pointer!=null&&destination.width()>0&&destination.height()>0) {
                int x=(int)Math.floor((event.getX()-destination.left)*PixelFrames.WIDTH/destination.width());
                int y=(int)Math.floor((event.getY()-destination.top)*PixelFrames.HEIGHT/destination.height());
                ready=false; pointer.release(x,y);
            }
        }
        return true;
    }
    @Override public boolean performClick() { super.performClick(); return true; }
}
