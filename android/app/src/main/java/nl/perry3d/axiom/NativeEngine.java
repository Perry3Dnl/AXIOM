package nl.perry3d.axiom;
import java.nio.charset.StandardCharsets;

final class NativeEngine {
    static { System.loadLibrary("axiom_engine"); }
    static synchronized native Result run(byte[] program, byte[] input);
    static final class Result {
        final int status;
        final long instruction;
        final String output, issue;
        Result(int status, long instruction, byte[] output, byte[] issue) {
            this.status = status; this.instruction = instruction;
            this.output = new String(output, StandardCharsets.UTF_8);
            this.issue = new String(issue, StandardCharsets.UTF_8);
        }
    }
}
