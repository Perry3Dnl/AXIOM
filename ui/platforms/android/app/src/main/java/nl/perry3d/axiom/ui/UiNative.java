package nl.perry3d.axiom.ui;
final class UiNative {
    static { System.loadLibrary("axiom_engine"); }
    static synchronized native int run(byte[] code, UiEngineService.Bridge bridge);
}
