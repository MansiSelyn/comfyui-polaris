"""Extract files from a .7z archive or a 7-Zip SFX exe using only the stdlib.

Used by install.bat to unpack the AMD HIP package without 7-Zip. Supports LZMA,
LZMA2, Copy and BCJ x86 coders; 7-Zip SFX streams are located by their 7z signature.
"""
import lzma
import os
import struct
import sys


SIG = b"7z\xbc\xaf'\x1c"


class Reader:
    def __init__(self, data, pos=0):
        self.data = data
        self.i = pos

    def byte(self):
        v = self.data[self.i]
        self.i += 1
        return v

    def num(self):
        b = self.byte()
        mask = 0x80
        val = 0
        for k in range(8):
            if not (b & mask):
                return val | ((b & (mask - 1)) << (8 * k))
            val |= self.byte() << (8 * k)
            mask >>= 1
        return val

    def raw(self, n):
        out = self.data[self.i:self.i + n]
        self.i += n
        return out

    def boolean_vector(self, count):
        return self.raw((count + 7) // 8)


def bit(vec, i):
    return (vec[i >> 3] >> (i & 7)) & 1


def read_streams(r):
    pack_pos = 0
    pack_sizes = []
    folders = []
    unpack_sizes = []
    sub_counts = []
    sub_sizes = []

    while True:
        tag = r.byte()
        if tag == 0:
            break
        if tag == 0x06:
            pack_pos = r.num()
            np = r.num()
            assert r.byte() == 0x09
            pack_sizes = [r.num() for _ in range(np)]
            t = r.byte()
            if t == 0x0A:
                defined = r.boolean_vector(np)
                for i in range(np):
                    if bit(defined, i):
                        r.raw(4)
                t = r.byte()
            assert t == 0
        elif tag == 0x07:
            assert r.byte() == 0x0B
            nf = r.num()
            assert r.byte() == 0
            total_out = 0
            total_in = 0
            for _ in range(nf):
                nc = r.num()
                coders = []
                for _ in range(nc):
                    flags = r.byte()
                    cid = r.raw(flags & 0x0F)
                    props = r.raw(r.num()) if flags & 0x20 else None
                    nin, nout = 1, 1
                    if flags & 0x10:
                        nin, nout = r.num(), r.num()
                    coders.append((cid, props, nin, nout))
                nouts = sum(c[3] for c in coders)
                nins = sum(c[2] for c in coders)
                bind = [(r.num(), r.num()) for _ in range(nouts - 1)]
                ext_in = nins - (nouts - 1)
                packed = [] if ext_in == 1 else [r.num() for _ in range(ext_in)]
                folders.append((coders, bind, packed))
                total_out += nouts
                total_in += ext_in
            assert r.byte() == 0x0C
            unpack_sizes = [r.num() for _ in range(total_out)]
            t = r.byte()
            if t == 0x0A:
                defined = r.boolean_vector(nf)
                for i in range(nf):
                    if bit(defined, i):
                        r.raw(4)
                t = r.byte()
            assert t == 0
            idx = 0
            for f in folders:
                if not f[2]:
                    f[2].append(idx)
                idx += len(f[2])
        elif tag == 0x08:
            while True:
                t = r.byte()
                if t == 0:
                    break
                if t == 0x0D:
                    sub_counts = [r.num() for _ in range(nf)]
                elif t == 0x09:
                    sub_sizes = [r.num() for _ in range(sum(c - 1 for c in sub_counts))]
                elif t == 0x0A:
                    defined = r.byte()
                    if defined == 1:
                        r.raw(4 * sum(sub_counts))
                else:
                    raise ValueError("unexpected substream tag 0x%02x" % t)
        else:
            raise ValueError("unexpected streams tag 0x%02x" % tag)

    if sub_counts and len(sub_sizes) == sum(sub_counts) - len(sub_counts):
        # The last substream size of each folder is omitted in the header; derive
        # it from that folder's final coder output unpack size. unpack_sizes is in
        # coder-output order across folders, and a folder's final output is its
        # last coder output (intermediate bound outputs share the same byte size).
        folder_out_sizes = []
        out_pos = 0
        for coders, _bind, _packed in folders:
            n_outs = sum(c[3] for c in coders)
            folder_out_sizes.append(unpack_sizes[out_pos + n_outs - 1])
            out_pos += n_outs
        pos = 0
        for fi, count in enumerate(sub_counts):
            folder_out = folder_out_sizes[fi]
            sub_sizes.insert(pos + count - 1, folder_out - sum(sub_sizes[pos:pos + count - 1]))
            pos += count
    return {
        "pack_pos": pack_pos,
        "pack_sizes": pack_sizes,
        "folders": folders,
        "unpack_sizes": unpack_sizes,
        "sub_counts": sub_counts,
        "sub_sizes": sub_sizes,
    }


def bcj_x86(data, start_offset):
    # liblzma's x86 BCJ filter matches 7-Zip's; run it via a no-op LZMA2 chain.
    f2 = [{"id": lzma.FILTER_LZMA2, "dict_size": 1 << 24}]
    payload = lzma.compress(data, format=lzma.FORMAT_RAW, filters=f2)
    return lzma.decompress(payload, format=lzma.FORMAT_RAW,
                           filters=[{"id": lzma.FILTER_X86, "start_offset": start_offset}] + f2)


def decode_coder(cid, props, data, out_size):
    if cid == b"\x00" or cid == b"\x03\x03\x01\x03":
        return data[:out_size]
    if cid == b"\x03\x01\x01":
        d = props[0]
        dec = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[{
            "id": lzma.FILTER_LZMA1,
            "dict_size": struct.unpack_from("<I", props, 1)[0],
            "lc": d % 9, "lp": (d // 9) % 5, "pb": d // 45,
        }])
    elif cid == b"\x21":
        p = props[0]
        dec = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[{
            "id": lzma.FILTER_LZMA2,
            "dict_size": (2 | (p & 1)) << (p // 2 + 11),
        }])
    else:
        raise ValueError("unsupported 7z coder %s" % cid.hex())
    return dec.decompress(data, max_length=out_size)


def decode_folder(streams, f, fi):
    coders, bind, packed = streams["folders"][fi]
    # unpack_sizes is flat in coder-output order across all folders; out_base is
    # folder-local, so add this folder's output offset.
    out_offset = 0
    for j in range(fi):
        out_offset += sum(c[3] for c in streams["folders"][j][0])
    total_out = sum(c[3] for c in coders)
    out_base = []
    n = 0
    for c in coders:
        out_base.append(n)
        n += c[3]
    in_base = []
    n = 0
    for c in coders:
        in_base.append(n)
        n += c[2]
    bound_out = {inp: out for inp, out in bind}
    inputs = []
    idx = 0
    for ci, c in enumerate(coders):
        c_inputs = []
        for k in range(c[2]):
            sid = in_base[ci] + k
            if sid in bound_out:
                c_inputs.append(("out", bound_out[sid]))
            else:
                c_inputs.append(("pack", packed[idx]))
                idx += 1
        inputs.append(c_inputs)

    pack_data = {}
    results = {}
    pending = list(range(len(coders)))
    while pending:
        progress = False
        for ci in pending:
            c_inputs = inputs[ci]
            if any(kind == "out" and ref not in results for kind, ref in c_inputs):
                continue
            parts = []
            for kind, ref in c_inputs:
                if kind == "out":
                    parts.append(results[ref])
                else:
                    if ref not in pack_data:
                        f.seek(streams["pack_pos"] + sum(streams["pack_sizes"][:ref]))
                        pack_data[ref] = f.read(streams["pack_sizes"][ref])
                    parts.append(pack_data[ref])
            results[out_base[ci]] = decode_coder(
                coders[ci][0], coders[ci][1], parts[0],
                streams["unpack_sizes"][out_offset + out_base[ci]])
            pending.remove(ci)
            progress = True
        if not progress:
            raise ValueError("cyclic 7z folder")

    consumed = {out for _, out in bind}
    final = [i for i in range(total_out) if i not in consumed]
    data = results[final[0]] if len(final) == 1 else b"".join(results[i] for i in final)
    has_bcj = any(c[0] == b"\x03\x03\x01\x03" for c in coders)
    return data, has_bcj


def parse_header(data):
    r = Reader(data)
    assert r.byte() == 0x01
    streams = None
    while True:
        tag = r.byte()
        if tag == 0:
            break
        if tag == 0x04:
            streams = read_streams(r)
        elif tag == 0x05:
            nfiles = r.num()
            props = {}
            while True:
                t = r.byte()
                if t == 0:
                    break
                props[t] = r.raw(r.num())
            return streams, nfiles, props
        else:
            raise ValueError("unexpected header tag 0x%02x" % tag)
    raise ValueError("missing FilesInfo in 7z header")


def open_7z(path):
    f = open(path, "rb")
    head = f.read(32)
    if head.startswith(SIG):
        sig_off = 0
    else:
        sig_off = -1
        while True:
            chunk = f.read(4 * 1024 * 1024)
            if not chunk:
                raise ValueError("no 7z archive found in %s" % path)
            idx = chunk.find(SIG)
            if idx >= 0:
                sig_off = f.tell() - len(chunk) + idx
                break
            f.seek(f.tell() - 6)
        f.seek(sig_off)
        head = f.read(32)
    assert head[:6] == SIG
    next_off, next_size, _ = struct.unpack_from("<QQI", head, 12)
    base = sig_off + 32

    f.seek(base + next_off)
    next_data = f.read(next_size)
    if next_data[0] == 0x17:
        enc = read_streams(Reader(next_data, 1))
        enc["pack_pos"] += base
        header = decode_folder(enc, f, 0)[0][:enc["unpack_sizes"][0]]
    else:
        header = next_data
    streams, nfiles, props = parse_header(header)
    streams["pack_pos"] += base
    return f, streams, nfiles, props


def extract(path, dest, wanted_names=None):
    f, streams, nfiles, props = open_7z(path)
    names = props[0x11][1:].decode("utf-16le").split("\x00")[:nfiles]
    empty_stream = props.get(0x0E)
    is_dir = props.get(0x03)  # kIsDir: boolean vector, bit i = file i is a directory
    sub_sizes = streams["sub_sizes"]
    folders = streams["folders"]

    folder_bounds = []
    pos = 0
    for fi, count in enumerate(streams["sub_counts"]):
        folder_bounds.append((pos, pos + count))
        pos += count

    # Non-empty-stream files map in order to the folder substreams.
    targets = {}
    idx = 0
    for i, name in enumerate(names):
        dir_flag = name.endswith("/")
        if is_dir is not None:
            dir_flag = dir_flag or bool(bit(is_dir, i))
        if empty_stream is None or not bit(empty_stream, i):
            # Has a stream: consumes one substream index.
            if not dir_flag and (wanted_names is None or name in wanted_names):
                for fi, (lo, hi) in enumerate(folder_bounds):
                    if lo <= idx < hi:
                        targets.setdefault(fi, []).append((idx - lo, name))
                        break
            idx += 1

    extracted = []
    for fi, items in targets.items():
        sizes = sub_sizes[folder_bounds[fi][0]:folder_bounds[fi][1]]
        folder_data, has_bcj = decode_folder(streams, f, fi)
        for local_idx, name in items:
            start = sum(sizes[:local_idx])
            content = folder_data[start:start + sizes[local_idx]]
            if not content:
                continue  # directory entry with a zero-length stream
            if has_bcj:
                content = bcj_x86(content, start)
            out_path = os.path.join(dest, name.replace("/", os.sep))
            if os.path.isdir(out_path):
                continue
            parent = os.path.dirname(out_path)
            if os.path.isfile(parent):
                os.remove(parent)
            os.makedirs(parent, exist_ok=True)
            with open(out_path, "wb") as out:
                out.write(content)
            extracted.append(out_path)
    f.close()
    return extracted


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("usage: extract_amd_hip.py <archive.exe|archive.7z> <dest> [name ...]")
        sys.exit(1)
    src, dst = sys.argv[1], sys.argv[2]
    wanted = set(sys.argv[3:]) if len(sys.argv) > 3 else None
    for p in extract(src, dst, wanted):
        print(p)
