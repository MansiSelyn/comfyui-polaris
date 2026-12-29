"""EXPERIMENTAL / DANGEROUS: binary patch for amdhip64.dll hipMemGetAccess AV.

This NOPs one call in hipMemGetAccess's error/logging tail (RVA 0x3A8D78,
call to internal logger). It may avoid the observed access violation in that
logging path, but it DOES NOT fix the underlying HIP runtime failure and may
hide errors or cause memory corruption / wrong results.

Backs up the original DLL before patching. Use at your own risk.

Run from repo root:
    python scripts/patch_amdhip64_av.py
    python scripts/patch_amdhip64_av.py "D:\\path\\to\\amdhip64.dll"
"""
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
DLL = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "hip/bin/amdhip64.dll"
BACKUP = DLL.with_suffix(".dll.bak_hipmemgetaccess")

# RVA 0x3A8D78 in amdhip64.dll (AMD 23.Q4 / HIP 5.7, 21,746,736 bytes)
# Original: E8 E3 C4 00 00  (call rel32 -> 0x1803b5260, internal logger)
RVA = 0x3A8D78
ORIG = bytes([0xE8, 0xE3, 0xC4, 0x00, 0x00])
PATCH = bytes([0x90, 0x90, 0x90, 0x90, 0x90])


def pe_offset(data: bytes, rva: int) -> int:
    # minimal PE64 RVA->file offset
    e_lfanew = int.from_bytes(data[0x3C:0x40], "little")
    nt = e_lfanew
    num_sections = int.from_bytes(data[nt + 6:nt + 8], "little")
    opt_size = int.from_bytes(data[nt + 20:nt + 22], "little")
    sec = nt + 24 + opt_size
    for _ in range(num_sections):
        va = int.from_bytes(data[sec + 12:sec + 16], "little")
        vsz = int.from_bytes(data[sec + 8:sec + 12], "little")
        raw = int.from_bytes(data[sec + 20:sec + 24], "little")
        if va <= rva < va + max(vsz, 1):
            return raw + (rva - va)
        sec += 40
    raise SystemExit("RVA not found in sections")


def main():
    data = bytearray(DLL.read_bytes())
    off = pe_offset(data, RVA)
    cur = bytes(data[off:off + 5])
    if cur == PATCH:
        print(f"already patched: {DLL}")
        return
    if cur != ORIG:
        raise SystemExit(f"unexpected bytes at RVA {hex(RVA)} (file offset {hex(off)}): {list(cur)}; aborting")
    if not BACKUP.exists():
        shutil.copy2(DLL, BACKUP)
        print(f"backup: {BACKUP}")
    data[off:off + 5] = PATCH
    DLL.write_bytes(data)
    print(f"patched: {DLL} (NOPed hipMemGetAccess error-log call at RVA {hex(RVA)})")


if __name__ == "__main__":
    main()
