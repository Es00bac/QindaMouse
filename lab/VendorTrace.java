// Emulate an allowlisted host report builder. Never execute vendor code natively.
// @category QindaMouse.Verification

import java.math.BigInteger;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import ghidra.app.emulator.EmulatorHelper;
import ghidra.app.script.GhidraScript;
import ghidra.framework.Application;
import ghidra.pcode.memstate.MemoryFaultHandler;
import ghidra.pcode.memstate.MemoryBank;
import ghidra.pcode.memstate.MemoryPage;
import ghidra.program.model.address.Address;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.lang.Register;

public class VendorTrace extends GhidraScript {
    private EmulatorHelper emu;
    private int width;
    private String sp, pc, resultReg;
    private JsonArray reports = new JsonArray();
    private JsonArray calls = new JsonArray();
    private List<long[]> writable = new ArrayList<>();

    private void checkWrite(long offset, int size) {
        if (size < 0 || offset < 0 || offset + size < offset ||
                (width == 4 && offset + size > 0x100000000L))
            throw new IllegalStateException("write address overflows ABI");
        long until = offset + size, cursor = offset;
        while (cursor < until) {
            long next = cursor;
            for (long[] span : writable)
                if (span[0] <= cursor && cursor < span[1]) next = Math.max(next, span[1]);
            if (next == cursor) throw new IllegalStateException("write outside declared memory at " + hex(cursor));
            cursor = next;
        }
    }

    // MemoryPageBank silently allocates pages on stores. A bank wrapper is
    // therefore necessary: a fault callback alone cannot bound p-code writes.
    private class BoundedBank extends MemoryBank {
        private final MemoryBank original;
        BoundedBank(MemoryBank original) {
            super(original.getSpace(), original.isBigEndian(), original.getPageSize(), original.getMemoryFaultHandler());
            this.original = original;
        }
        @Override public int getChunk(long offset, int size, byte[] result, boolean stopOnUninitialized) {
            int got = original.getChunk(offset, size, result, true);
            if (got != size) throw new IllegalStateException("uninitialized memory read at " + hex(offset) + " length " + size);
            return got;
        }
        @Override public void setChunk(long offset, int size, byte[] value) {
            checkWrite(offset, size);
            original.setChunk(offset, size, value);
        }
        @Override public void setInitialized(long offset, int size, boolean initialized) {
            checkWrite(offset, size);
            original.setInitialized(offset, size, initialized);
        }
        @Override protected MemoryPage getPage(long offset) { throw new UnsupportedOperationException(); }
        @Override protected void setPage(long offset, byte[] value, int skip, int size, int sourceOffset) { throw new UnsupportedOperationException(); }
        @Override protected void setPageInitialized(long offset, boolean initialized, int skip, int size, int sourceOffset) { throw new UnsupportedOperationException(); }
    }

    private long num(JsonElement e) {
        String s = e.getAsString();
        return s.startsWith("0x") ? Long.parseUnsignedLong(s.substring(2), 16) : Long.parseLong(s);
    }

    private String hex(long value) { return "0x" + Long.toHexString(value); }
    private Address addr(long value) { return currentProgram.getAddressFactory().getDefaultAddressSpace().getAddress(value); }

    private byte[] bytes(String value) {
        byte[] out = new byte[value.length() / 2];
        for (int i = 0; i < out.length; ++i) out[i] = (byte)Integer.parseInt(value.substring(i * 2, i * 2 + 2), 16);
        return out;
    }

    private String hexBytes(byte[] value) {
        StringBuilder s = new StringBuilder();
        for (byte b : value) s.append(String.format("%02x", b & 255));
        return s.toString();
    }

    private long read(long address, int size) {
        byte[] b = emu.readMemory(addr(address), size);
        long v = 0;
        for (int i = size - 1; i >= 0; --i) v = (v << 8) | (b[i] & 255L);
        return v;
    }

    private long value(JsonObject selector) {
        if (selector.has("value")) return num(selector.get("value"));
        if (selector.has("reg")) return emu.readRegister(selector.get("reg").getAsString()).longValue();
        if (selector.has("stack")) {
            int size = selector.has("size") ? (int)num(selector.get("size")) : width;
            return read(emu.readRegister(sp).longValue() + num(selector.get("stack")), size);
        }
        if (selector.has("memory")) {
            int size = selector.has("size") ? (int)num(selector.get("size")) : width;
            return read(num(selector.get("memory")), size);
        }
        throw new IllegalArgumentException("unknown value selector " + selector);
    }

    private void ret(JsonObject call, long result) {
        long stack = emu.readRegister(sp).longValue();
        long dest = read(stack, width);
        long pop = call.has("stack_pop") ? num(call.get("stack_pop")) : 0;
        emu.writeRegister(resultReg, result);
        emu.writeRegister(sp, stack + width + pop);
        emu.writeRegister(pc, dest);
    }

    private int length(long n) {
        if (n <= 0 || n > 65536) throw new IllegalArgumentException("buffer length out of range: " + n);
        return (int)n;
    }

    private void hook(JsonObject hook) {
        long buffer = value(hook.getAsJsonObject("buffer"));
        int len = length(value(hook.getAsJsonObject("length")));
        JsonObject report = new JsonObject();
        report.addProperty("kind", hook.get("kind").getAsString());
        report.addProperty("call", hex(num(hook.get("at"))));
        report.addProperty("buffer", hex(buffer));
        report.addProperty("data", hexBytes(emu.readMemory(addr(buffer), len)));
        reports.add(report);
        ret(hook, hook.has("return") ? value(hook.getAsJsonObject("return")) : len);
    }

    private void stub(JsonObject stub) {
        String kind = stub.get("kind").getAsString();
        JsonObject log = new JsonObject();
        log.addProperty("at", hex(num(stub.get("at"))));
        log.addProperty("kind", kind);
        long result = 0;
        if (kind.equals("memset") || kind.equals("memcpy")) {
            long dest = value(stub.getAsJsonObject("dest"));
            int len = length(value(stub.getAsJsonObject("length")));
            byte[] data;
            if (kind.equals("memset")) {
                data = new byte[len];
                Arrays.fill(data, (byte)value(stub.getAsJsonObject("value")));
            } else {
                data = emu.readMemory(addr(value(stub.getAsJsonObject("src"))), len);
            }
            emu.writeMemory(addr(dest), data);
            log.addProperty("dest", hex(dest));
            log.addProperty("length", len);
            result = dest;
        } else if (kind.equals("return")) {
            result = value(stub.getAsJsonObject("return"));
        } else throw new IllegalArgumentException("unknown stub kind " + kind);
        log.addProperty("return", hex(result));
        calls.add(log);
        ret(stub, result);
    }

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length != 2) throw new IllegalArgumentException("request.json trace.json required");
        JsonObject request = JsonParser.parseString(Files.readString(Path.of(args[0]))).getAsJsonObject();
        JsonObject c = request.getAsJsonObject("case");
        int bits = c.get("bits").getAsInt();
        width = bits / 8;
        if (currentProgram.getDefaultPointerSize() != width || currentProgram.getLanguage().isBigEndian())
            throw new IllegalArgumentException("case ABI differs from imported binary");
        sp = bits == 32 ? "ESP" : "RSP";
        pc = bits == 32 ? "EIP" : "RIP";
        resultReg = bits == 32 ? "EAX" : "RAX";
        emu = new EmulatorHelper(currentProgram);
        // Every input register is deterministic; uninitialized RAM is an error.
        emu.setMemoryFaultHandler(new MemoryFaultHandler() {
            public boolean unknownAddress(Address a, boolean write) {
                throw new IllegalStateException("unknown memory address " + a);
            }
            public boolean uninitializedRead(Address a, int size, byte[] buf, int offset) {
                throw new IllegalStateException("uninitialized memory read at " + a + " length " + size);
            }
        });
        try {
            for (JsonElement item : c.getAsJsonArray("memory")) {
                JsonObject m = item.getAsJsonObject();
                long base = num(m.get("address"));
                int size = m.has("size") ? (int)num(m.get("size")) : m.get("data").getAsString().length() / 2;
                writable.add(new long[]{base, base + size});
            }
            var state = emu.getEmulator().getMemState();
            var space = currentProgram.getAddressFactory().getDefaultAddressSpace();
            state.setMemoryBank(new BoundedBank(state.getMemoryBank(space)));
            // Zero physical storage first. A lazy fault callback receives a
            // suffix that may include initialized subregister bytes, so it
            // must never fill that suffix and erase a preceding CH/AH write.
            for (Register reg : currentProgram.getLanguage().getRegisters()) {
                Register base = reg.getBaseRegister();
                if (!base.isProcessorContext() && base.getAddress().getAddressSpace().isRegisterSpace()) {
                    int size = base.getMinimumByteSize();
                    state.setChunk(new byte[size], base.getAddress().getAddressSpace(), base.getAddress().getOffset(), size);
                }
            }
            for (JsonElement item : c.getAsJsonArray("memory")) {
                JsonObject m = item.getAsJsonObject();
                byte[] initial = m.has("data") ? bytes(m.get("data").getAsString()) : new byte[0];
                int size = m.has("size") ? (int)num(m.get("size")) : initial.length;
                long base = num(m.get("address"));
                for (MemoryBlock block : currentProgram.getMemory().getBlocks()) {
                    if (block.isExecute() && base <= block.getEnd().getOffset() &&
                            block.getStart().getOffset() < base + size)
                        throw new IllegalArgumentException("initial memory overlaps executable image block " + block.getName());
                }
                byte[] data = new byte[size];
                System.arraycopy(initial, 0, data, 0, initial.length);
                emu.writeMemory(addr(num(m.get("address"))), data);
            }
            var registers = new ArrayList<>(c.getAsJsonObject("registers").entrySet());
            // Alias ordering must not depend on JSON object insertion order:
            // initialize wider registers first, then more specific aliases.
            registers.sort((a, b) -> {
                Register ra = currentProgram.getLanguage().getRegister(a.getKey());
                Register rb = currentProgram.getLanguage().getRegister(b.getKey());
                if (ra == null || rb == null) throw new IllegalArgumentException("unknown initial register");
                int order = Integer.compare(rb.getBitLength(), ra.getBitLength());
                return order != 0 ? order : a.getKey().compareTo(b.getKey());
            });
            for (Map.Entry<String, JsonElement> reg : registers)
                emu.writeRegister(reg.getKey(), new BigInteger(Long.toUnsignedString(num(reg.getValue()))));
            emu.writeRegister(pc, num(c.get("entry")));
            emu.enableMemoryWriteTracking(true);
            Map<Long, JsonObject> hooks = new LinkedHashMap<>(), stubs = new LinkedHashMap<>();
            if (c.has("hooks")) for (JsonElement h : c.getAsJsonArray("hooks")) {
                JsonObject hook = h.getAsJsonObject(); hooks.put(num(hook.get("at")), hook);
            }
            if (c.has("stubs")) for (JsonElement s : c.getAsJsonArray("stubs")) {
                JsonObject stub = s.getAsJsonObject(); stubs.put(num(stub.get("at")), stub);
            }
            long stop = num(c.get("stop"));
            int max = c.has("max_steps") ? c.get("max_steps").getAsInt() : 100000;
            int steps = 0, instructions = 0;
            while (true) {
                monitor.checkCancelled();
                long here = emu.getExecutionAddress().getOffset();
                if (here == stop) break;
                if (++steps > max) throw new IllegalStateException("instruction budget exceeded");
                if (hooks.containsKey(here)) { hook(hooks.get(here)); continue; }
                if (stubs.containsKey(here)) { stub(stubs.get(here)); continue; }
                boolean allowed = false;
                for (JsonElement interval : c.getAsJsonArray("execution")) {
                    JsonArray pair = interval.getAsJsonArray();
                    if (num(pair.get(0)) <= here && here < num(pair.get(1))) { allowed = true; break; }
                }
                if (!allowed) throw new IllegalStateException("unlisted execution address " + hex(here));
                if (!emu.step(monitor)) throw new IllegalStateException("p-code failed at " + hex(here) + ": " + emu.getLastError());
                ++instructions;
            }
            JsonArray observations = new JsonArray();
            for (MemoryBlock block : currentProgram.getMemory().getBlocks()) {
                if (block.isExecute() && emu.getTrackedMemoryWriteSet().intersects(block.getStart(), block.getEnd()))
                    throw new IllegalStateException("vendor execution modified executable image block " + block.getName());
            }
            if (c.has("observations")) for (JsonElement o : c.getAsJsonArray("observations")) {
                JsonObject spec = o.getAsJsonObject(), observed = new JsonObject();
                long address = value(spec.getAsJsonObject("address"));
                observed.add("id", spec.get("id"));
                observed.add("kind", spec.get("kind"));
                observed.addProperty("address", hex(address));
                observed.addProperty("data", hexBytes(emu.readMemory(addr(address), length(num(spec.get("length"))))));
                observations.add(observed);
            }
            JsonObject oracle = new JsonObject();
            oracle.addProperty("kind", "ghidra-pcode-host");
            oracle.addProperty("ghidra_version", Application.getApplicationVersion());
            oracle.addProperty("language", currentProgram.getLanguageID().toString());
            oracle.add("source", request.get("source"));
            oracle.add("case_id", c.get("id"));
            oracle.add("case_sha256", request.get("case_sha256"));
            oracle.add("entry", c.get("entry"));
            oracle.add("stop", c.get("stop"));
            oracle.add("inputs", c.get("inputs"));
            oracle.addProperty("instructions", instructions);
            oracle.addProperty("dispatches", steps);
            oracle.addProperty("unspecified_registers", "zero");
            oracle.add("stub_calls", calls);
            JsonObject result = new JsonObject();
            result.addProperty("version", 1);
            result.add("oracle", oracle);
            result.add("reports", reports);
            result.add("observations", observations);
            Gson gson = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create();
            Files.writeString(Path.of(args[1]), gson.toJson(result) + "\n");
            println("Captured " + reports.size() + " reports and " + observations.size() + " records after " + instructions + " p-code instructions");
        } finally { emu.dispose(); }
    }
}
