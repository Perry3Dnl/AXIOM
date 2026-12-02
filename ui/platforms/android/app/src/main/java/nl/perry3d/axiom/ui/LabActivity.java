package nl.perry3d.axiom.ui;
/** Runs the AXIOM UI laboratory on the existing pixel device bridge. */
public final class LabActivity extends PixelActivity {
    @Override protected boolean labMode() { return true; }
    @Override protected String programAsset() { return "lab.axiom"; }
}
