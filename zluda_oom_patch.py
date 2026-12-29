"""TEMPORARY DIAGNOSTIC: external, in-memory patch for ZLUDA 854c58e + HIP 5.7.1 on Windows x64.
Nothing on disk is modified. Put next to ComfyUI's main.py and run:

    python zluda_oom_patch.py

It hooks ZLUDA's import table for amdhip64, logs every HIP call that returns
"out of memory", and retries kernel launches/module loads once after a sync.
Remove when the real ZLUDA/HIP gfx803 OOM issue is fixed.
"""
import os, sys

import ctypes as C
import importlib.abc, importlib.machinery, runpy
from ctypes import wintypes as W

OOM = 2
LOG = "zluda_oom_patch.log"
P, U, I, S = C.c_void_p, C.c_uint, C.c_int, C.c_size_t

SIGS = {
    "hipModuleLaunchKernel": [P, U, U, U, U, U, U, U, P, P, P],
    "hipModuleLoadData": [P, P],
    "hipModuleGetFunction": [P, P, C.c_char_p],
    "hipMalloc": [P, S],
    "hipMallocPitch": [P, P, S, S],
    "hipMallocManaged": [P, S, U],
    "hipHostMalloc": [P, S, U],
    "hipHostRegister": [P, S, U],
    "hipStreamCreateWithPriority": [P, U, I],
    "hipEventCreate": [P],
}
RETRY = {"hipModuleLaunchKernel", "hipModuleLoadData"}

k32 = C.WinDLL("kernel32", use_last_error=True)
psapi = C.WinDLL("psapi", use_last_error=True)
k32.GetCurrentProcess.restype = W.HANDLE
k32.GetModuleHandleW.restype = W.HMODULE
k32.GetModuleHandleW.argtypes = [W.LPCWSTR]
k32.GetProcAddress.restype = P
k32.GetProcAddress.argtypes = [W.HMODULE, C.c_char_p]
k32.GetModuleFileNameW.argtypes = [W.HMODULE, W.LPWSTR, W.DWORD]
k32.VirtualProtect.argtypes = [P, S, W.DWORD, C.POINTER(W.DWORD)]
psapi.EnumProcessModules.argtypes = [W.HANDLE, C.POINTER(W.HMODULE), W.DWORD, C.POINTER(W.DWORD)]

names = {}      # hipFunction_t -> kernel name
keep = []       # callbacks must stay alive
done = set()    # patched IAT slots
hip = {}        # helper functions from amdhip64


def log(msg):
    line = "[zluda_oom_patch] " + msg
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def describe(name, args):
    if name == "hipModuleLaunchKernel":
        func = args[0]
        msg = f"kernel={names.get(func, hex(func or 0))} grid={args[1:4]} block={args[4:7]} shmem={args[7]}"
        if "attr" in hip:
            v = I()
            # 3 = private (scratch) bytes per thread
            if hip["attr"](C.byref(v), 3, func) == 0:
                # wave64 * 32 waves per CU * 32 CUs (RX 570)
                msg += f" private={v.value}B est_scratch={v.value * 64 * 32 * 32 / 2**20:.0f}MiB"
        return msg
    if name in ("hipMalloc", "hipHostMalloc", "hipHostRegister", "hipMallocManaged"):
        return f"size={args[1] / 2**20:.1f}MiB"
    return ""


def make_hook(name, addr):
    proto = C.CFUNCTYPE(I, *SIGS[name])
    real = proto(addr)

    def hook(*args):
        rc = real(*args)
        try:
            if name == "hipModuleGetFunction" and rc == 0:
                names[P.from_address(args[0]).value] = args[2].decode(errors="replace")
            if rc == OOM:
                log(f"{name} -> OOM  {describe(name, args)}")
                if name in RETRY and "sync" in hip:
                    hip["sync"]()
                    rc = real(*args)
                    log(f"{name} retry -> {rc}")
        except Exception as e:
            log(f"hook error in {name}: {e!r}")
        return rc

    cb = proto(hook)
    keep.append(cb)
    return C.cast(cb, P).value


def rd(addr, t=C.c_uint32):
    return t.from_address(addr).value


def patch_module(base):
    pe = base + rd(base + 0x3C)
    if rd(pe + 24, C.c_uint16) != 0x20B:        # PE32+ only
        return 0
    imp = rd(pe + 24 + 112 + 8)                 # import directory RVA
    if not imp:
        return 0
    count, d = 0, base + imp
    while rd(d + 12):
        dll = C.string_at(base + rd(d + 12)).decode(errors="replace").lower()
        if dll.startswith("amdhip64"):
            hmod = k32.GetModuleHandleW(dll)
            if "sync" not in hip:
                for key, sym, proto in (
                    ("sync", b"hipDeviceSynchronize", C.CFUNCTYPE(I)),
                    ("attr", b"hipFuncGetAttribute", C.CFUNCTYPE(I, C.POINTER(I), I, P)),
                ):
                    a = k32.GetProcAddress(hmod, sym)
                    if a:
                        hip[key] = proto(a)
            names_rva = rd(d) or rd(d + 16)
            iat = base + rd(d + 16)
            i = 0
            while True:
                entry = rd(base + names_rva + i * 8, C.c_uint64)
                if not entry:
                    break
                slot = iat + i * 8
                i += 1
                if entry >> 63 or slot in done:
                    continue
                fn = C.string_at(base + entry + 2).decode()
                if fn not in SIGS:
                    continue
                new = make_hook(fn, rd(slot, C.c_uint64))
                old = W.DWORD()
                if not k32.VirtualProtect(slot, 8, 0x04, C.byref(old)):
                    raise C.WinError(C.get_last_error())
                C.c_uint64.from_address(slot).value = new
                k32.VirtualProtect(slot, 8, old.value, C.byref(old))
                done.add(slot)
                count += 1
        d += 20
    return count


def install():
    mods, need = (W.HMODULE * 2048)(), W.DWORD()
    psapi.EnumProcessModules(k32.GetCurrentProcess(), mods, C.sizeof(mods), C.byref(need))
    for h in mods[: need.value // C.sizeof(W.HMODULE)]:
        try:
            n = patch_module(h)
        except Exception as e:
            log(f"patch failed: {e!r}")
            continue
        if n:
            buf = C.create_unicode_buffer(1024)
            k32.GetModuleFileNameW(h, buf, 1024)
            log(f"hooked {n} HIP imports in {buf.value}")
    if not done:
        log("WARNING: no module importing amdhip64 found, nothing hooked")


class AfterImport(importlib.abc.MetaPathFinder):
    """Runs install() once comfy.model_management has initialised CUDA."""
    TARGET = "comfy.model_management"

    def find_spec(self, fullname, path, target=None):
        if fullname != self.TARGET:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        if spec:
            run = spec.loader.exec_module
            def exec_module(module):
                run(module)
                install()
            spec.loader.exec_module = exec_module
        return spec


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    main = os.path.join(here, "main.py")
    sys.path.insert(0, here)
    if "--zluda" not in sys.argv:       # backend selector only, so you don't have to type it
        sys.argv.append("--zluda")
    sys.meta_path.insert(0, AfterImport())
    sys.argv[0] = main
    runpy.run_path(main, run_name="__main__")
