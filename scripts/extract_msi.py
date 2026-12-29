"""Extract files from a Windows MSI to a directory (admin-install style, no msiexec).

Used by install.bat to unpack ROCm_Libs_RT.msi when msiexec /a fails.
Reads MSI tables via msi.dll and expands embedded cabinets with expand.exe.
"""
import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import tempfile

MSIDBOPEN_READONLY = 0
ERROR_NO_MORE_ITEMS = 259

msi = ctypes.WinDLL("msi.dll")
msi.MsiOpenDatabaseW.argtypes = [wt.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(wt.HANDLE)]
msi.MsiOpenDatabaseW.restype = wt.UINT
msi.MsiDatabaseOpenViewW.argtypes = [wt.HANDLE, wt.LPCWSTR, ctypes.POINTER(wt.HANDLE)]
msi.MsiDatabaseOpenViewW.restype = wt.UINT
msi.MsiViewExecute.argtypes = [wt.HANDLE, wt.HANDLE]
msi.MsiViewExecute.restype = wt.UINT
msi.MsiViewFetch.argtypes = [wt.HANDLE, ctypes.POINTER(wt.HANDLE)]
msi.MsiViewFetch.restype = wt.UINT
msi.MsiRecordGetStringW.argtypes = [wt.HANDLE, wt.UINT, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
msi.MsiRecordGetStringW.restype = wt.UINT
msi.MsiRecordGetInteger.argtypes = [wt.HANDLE, wt.UINT]
msi.MsiRecordGetInteger.restype = ctypes.c_int
msi.MsiRecordReadStream.argtypes = [wt.HANDLE, wt.UINT, ctypes.c_char_p, ctypes.POINTER(wt.DWORD)]
msi.MsiRecordReadStream.restype = wt.UINT
msi.MsiCloseHandle.argtypes = [wt.HANDLE]
msi.MsiCloseHandle.restype = wt.UINT


def check(rc, what):
    if rc != 0:
        raise RuntimeError("%s failed: %d" % (what, rc))


def query(db, sql):
    view = wt.HANDLE()
    check(msi.MsiDatabaseOpenViewW(db, sql, ctypes.byref(view)), "MsiDatabaseOpenView")
    check(msi.MsiViewExecute(view, 0), "MsiViewExecute")
    rows = []
    while True:
        rec = wt.HANDLE()
        rc = msi.MsiViewFetch(view, ctypes.byref(rec))
        if rc == ERROR_NO_MORE_ITEMS:
            break
        check(rc, "MsiViewFetch")
        rows.append(rec)
    msi.MsiCloseHandle(view)
    return rows


def rec_str(rec, field):
    sz = wt.DWORD(256)
    buf = ctypes.create_unicode_buffer(sz.value)
    rc = msi.MsiRecordGetStringW(rec, field, buf, ctypes.byref(sz))
    if rc == 234:  # ERROR_MORE_DATA
        buf = ctypes.create_unicode_buffer(sz.value + 1)
        check(msi.MsiRecordGetStringW(rec, field, buf, ctypes.byref(sz)), "MsiRecordGetString")
    elif rc != 0:
        return ""
    return buf.value


def rec_int(rec, field):
    return msi.MsiRecordGetInteger(rec, field)


def close_rows(rows):
    for r in rows:
        msi.MsiCloseHandle(r)


def read_stream(db, name, out_path):
    view = wt.HANDLE()
    check(msi.MsiDatabaseOpenViewW(db, "SELECT Name, Data FROM _Streams WHERE Name=?", ctypes.byref(view)), "MsiDatabaseOpenView(_Streams)")
    # bind record param - easier to use raw SQL literal; names are safe constants
    msi.MsiCloseHandle(view)
    view = wt.HANDLE()
    sql = "SELECT Name, Data FROM _Streams WHERE Name='%s'" % name.replace("'", "''")
    check(msi.MsiDatabaseOpenViewW(db, sql, ctypes.byref(view)), "MsiDatabaseOpenView(_Streams)")
    check(msi.MsiViewExecute(view, 0), "MsiViewExecute(_Streams)")
    rec = wt.HANDLE()
    rc = msi.MsiViewFetch(view, ctypes.byref(rec))
    if rc != 0:
        msi.MsiCloseHandle(view)
        raise RuntimeError("stream %s not found: %d" % (name, rc))
    buf = ctypes.create_string_buffer(65536)
    with open(out_path, "wb") as f:
        while True:
            sz = wt.DWORD(len(buf))
            rc = msi.MsiRecordReadStream(rec, 2, buf, ctypes.byref(sz))
            if rc != 0 or sz.value == 0:
                break
            f.write(buf.raw[:sz.value])
    msi.MsiCloseHandle(rec)
    msi.MsiCloseHandle(view)


def build_dir_map(db):
    rows = query(db, "SELECT Directory, Directory_Parent, DefaultDir FROM Directory")
    dirs = {}
    for r in rows:
        dirs[rec_str(r, 1)] = (rec_str(r, 2), rec_str(r, 3))
    close_rows(rows)

    cache = {}

    def resolve(name):
        if name in cache:
            return cache[name]
        if name not in dirs:
            cache[name] = name
            return name
        parent, default = dirs[name]
        default = default.split("|")[-1].split(":")[-1]
        if default == ".":
            default = ""
        if not parent or parent == name:
            path = default
        else:
            base = resolve(parent)
            path = os.path.join(base, default) if default else base
        cache[name] = path
        return path

    for name in dirs:
        resolve(name)
    return cache


def main(msi_path, target_dir):
    db = wt.HANDLE()
    check(msi.MsiOpenDatabaseW(msi_path, MSIDBOPEN_READONLY, ctypes.byref(db)), "MsiOpenDatabase")

    dir_map = build_dir_map(db)

    rows = query(db, "SELECT Component, Directory_ FROM Component")
    comp_dir = {}
    for r in rows:
        comp_dir[rec_str(r, 1)] = rec_str(r, 2)
    close_rows(rows)

    rows = query(db, "SELECT File, Component_, FileName FROM File")
    files = []
    for r in rows:
        fid = rec_str(r, 1)
        comp = rec_str(r, 2)
        fname = rec_str(r, 3).split("|")[-1]
        d = dir_map.get(comp_dir.get(comp, ""), "")
        files.append((fid, os.path.join(target_dir, d, fname)))
    close_rows(rows)

    rows = query(db, "SELECT DiskId, Cabinet FROM Media ORDER BY DiskId")
    cabs = []
    for r in rows:
        cab = rec_str(r, 2)
        if cab.startswith("#"):
            cabs.append(cab[1:])
    close_rows(rows)

    with tempfile.TemporaryDirectory() as tmp:
        for cab in cabs:
            cab_path = os.path.join(tmp, cab)
            read_stream(db, cab, cab_path)
            expand_dir = os.path.join(tmp, "x_" + cab)
            os.makedirs(expand_dir, exist_ok=True)
            subprocess.check_call(["expand.exe", "-F:*", cab_path, expand_dir],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # map extracted FileId -> path
            by_id = {fid.lower(): dest for fid, dest in files}
            for name in os.listdir(expand_dir):
                dest = by_id.get(name.lower())
                if not dest:
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                os.replace(os.path.join(expand_dir, name), dest)

    msi.MsiCloseHandle(db)
    print("extracted %d files" % len(files))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: extract_msi.py <package.msi> <target_dir>")
        sys.exit(1)
    main(sys.argv[1], sys.argv[2])
