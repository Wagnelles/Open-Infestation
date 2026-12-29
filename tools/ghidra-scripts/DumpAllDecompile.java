// DumpAllDecompile: decompile every function and write C-like text to a file.
// Usage: -postScript DumpAllDecompile <output-file>
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionIterator;
import ghidra.util.task.ConsoleTaskMonitor;
import java.io.FileWriter;
import java.io.PrintWriter;

public class DumpAllDecompile extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        String out = args.length > 0 ? args[0] : "decompiled.c";
        DecompInterface di = new DecompInterface();
        di.setOptions(new ghidra.app.decompiler.DecompInterface().getOptions());
        di.openProgram(currentProgram);
        PrintWriter w = new PrintWriter(new FileWriter(out));
        FunctionIterator funcs = currentProgram.getFunctionManager().getFunctions(true);
        int ok = 0, fail = 0;
        while (funcs.hasNext()) {
            Function f = funcs.next();
            w.println("// ===== " + f.getName() + " @ " + f.getEntryPoint() + " =====");
            DecompileResults res = di.decompileFunction(f, 60, new ConsoleTaskMonitor());
            if (res != null && res.getDecompiledFunction() != null) {
                w.println(res.getDecompiledFunction().getC());
                ok++;
            } else {
                w.println("// DECOMPILE FAILED: " + (res != null ? res.getErrorMessage() : "null"));
                fail++;
            }
        }
        w.close();
        di.dispose();
        println("DumpAllDecompile: ok=" + ok + " fail=" + fail + " -> " + out);
    }
}
