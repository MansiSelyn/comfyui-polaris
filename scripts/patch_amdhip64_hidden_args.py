"""Apply the gfx803 hidden-argument width fix to the project amdhip64.dll.

HIP 5.7 writes hidden_private_base / hidden_shared_base as 8-byte values into
4-byte gfx8 kernel-argument slots; when hidden_shared_base is the last argument
the overflow corrupts the adjacent pointer, which crashes later in HIP cleanup
(refcount release / unmap). This narrows both stores to 32-bit writes.

Community fix from lshqqytiger/ZLUDA#145. The offsets below are raw file offsets
for the AMD 23.Q4 HIP 5.7 amdhip64.dll (21,746,736 bytes, SHA-256 de227a4f...);
the expected bytes are checked before anything is written.

Usage:
    python scripts/patch_amdhip64_hidden_args.py [path-to-amdhip64.dll]
"""
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
DLL = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "hip" / "bin" / "amdhip64.dll"
BACKUP = DLL.with_name(DLL.name + ".bak_hiddenargs")

# (raw file offset, original 4 bytes, patched 4 bytes)
PATCHES = [
    (0x484A32, bytes.fromhex("4A890C3A"), bytes.fromhex("42890C3A")),
    (0x484A4B, bytes.fromhex("4A890C3A"), bytes.fromhex("42890C3A")),
]


def main():
    if not DLL.exists():
        raise SystemExit(f"amdhip64.dll not found: {DLL}")

    data = bytearray(DLL.read_bytes())
    changes = 0
    for offset, original, patched in PATCHES:
        current = bytes(data[offset:offset + 4])
        if current == patched:
            print(f"already patched at {offset:#x}")
            continue
        if current != original:
            raise SystemExit(
                f"unexpected bytes at {offset:#x}: {list(current)} "
                f"(expected {list(original)}); unsupported DLL version, leaving file unchanged"
            )
        data[offset:offset + 4] = patched
        changes += 1
        print(f"patched {offset:#x}: {original.hex()} -> {patched.hex()}")

    if changes == 0:
        print(f"already patched: {DLL}")
        return

    if not BACKUP.exists():
        shutil.copy2(DLL, BACKUP)
        print(f"backup: {BACKUP}")
    DLL.write_bytes(data)
    print(f"done: {DLL} ({changes} site(s))")


if __name__ == "__main__":
    main()
