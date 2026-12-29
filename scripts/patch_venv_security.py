import argparse
import pathlib
import re
import sys


def read_text(path):
    return pathlib.Path(path).read_bytes().decode("utf-8")


def write_text(path, text):
    pathlib.Path(path).write_bytes(text.encode("utf-8"))


def replace_once(text, old, new, label, path):
    if new in text:
        return text, False
    if old not in text:
        old_crlf = old.replace("\n", "\r\n")
        new_crlf = new.replace("\n", "\r\n")
        if new_crlf in text:
            return text, False
        if old_crlf in text:
            return text.replace(old_crlf, new_crlf, 1), True
        raise RuntimeError(f"{label}: expected pattern not found in {path}")
    return text.replace(old, new, 1), True


def replace_optional(text, old, new):
    if new in text:
        return text, False
    if old not in text:
        old_crlf = old.replace("\n", "\r\n")
        new_crlf = new.replace("\n", "\r\n")
        if new_crlf in text:
            return text, False
        if old_crlf in text:
            return text.replace(old_crlf, new_crlf, 1), True
        return text, False
    return text.replace(old, new, 1), True


def site_packages(venv):
    root = pathlib.Path(venv)
    direct = root / "Lib" / "site-packages"
    if direct.is_dir():
        return direct
    matches = list(root.glob("lib/python*/site-packages"))
    if len(matches) == 1:
        return matches[0]
    raise RuntimeError(f"Could not find site-packages under {root}")


def torch_version(sp):
    version_file = sp / "torch" / "version.py"
    if not version_file.exists():
        return None
    text = read_text(version_file)
    for line in text.splitlines():
        if line.startswith("__version__ = "):
            return line.split("=", 1)[1].strip().strip("'\"")
    return None


def transformers_version(sp):
    init_file = sp / "transformers" / "__init__.py"
    if not init_file.exists():
        return None
    text = read_text(init_file)
    for line in text.splitlines():
        if line.startswith("__version__ = "):
            return line.split("=", 1)[1].strip().strip("'\"")
    return None


def patch_torch(sp):
    version = torch_version(sp)
    if version is None:
        print("torch: not installed, skipping")
        return
    if not version.startswith("2.4.1"):
        raise RuntimeError(f"torch: unsupported version {version}; expected 2.4.1.x")

    ser = sp / "torch" / "serialization.py"
    wou = sp / "torch" / "_weights_only_unpickler.py"
    if not ser.exists() or not wou.exists():
        raise RuntimeError(f"torch {version}: missing expected files in {sp / 'torch'}")

    text = read_text(ser)
    changed = False

    old = """    if f_should_read_directly and f.tell() == 0:
        # legacy_load requires that f has fileno()
        # only if offset is zero we can attempt the legacy tar file loader
        try:
            return legacy_load(f)
        except tarfile.TarError:
            if _is_zipfile(f):"""
    new = """    if f_should_read_directly and f.tell() == 0:
        # legacy_load requires that f has fileno()
        # only if offset is zero we can attempt the legacy tar file loader
        try:
            if pickle_module is _weights_only_unpickler:
                if hasattr(f, "seekable") and not f.seekable():
                    pass
                else:
                    pos = f.tell()
                    try:
                        is_tar = tarfile.is_tarfile(f)
                    finally:
                        f.seek(pos)
                    if is_tar:
                        raise RuntimeError(
                            "Cannot use ``weights_only=True`` with files saved in the legacy .tar format. "
                            "Please resave the model with torch.save and _use_new_zipfile_serialization=True."
                        )
            return legacy_load(f)
        except tarfile.TarError:
            if _is_zipfile(f):"""
    text, did = replace_once(text, old, new, "CVE-2025-32434", ser)
    changed = changed or did

    old = """    def load_tensor(dtype, numel, key, location):
        name = f'data/{key}'
        if torch._guards.detect_fake_mode(None) is not None:
            nbytes = numel * torch._utils._element_size(dtype)
            storage = torch.UntypedStorage(nbytes, device='meta')
        elif overall_storage is not None:
            storage_offset = zip_file.get_record_offset(name)
            storage = overall_storage[storage_offset:storage_offset + numel]
        else:
            storage = zip_file.get_storage_from_record(name, numel, torch.UntypedStorage)._typed_storage()._untyped_storage
        # swap here if byteswapping is needed"""
    new = """    def load_tensor(dtype, numel, key, location):
        name = f'data/{key}'
        if not isinstance(numel, int) or isinstance(numel, bool) or numel < 0:
            raise RuntimeError(f"Invalid storage size {numel!r} for key {key!r}")
        if torch._guards.detect_fake_mode(None) is not None:
            nbytes = numel * torch._utils._element_size(dtype)
            storage = torch.UntypedStorage(nbytes, device='meta')
        elif overall_storage is not None:
            storage_offset = zip_file.get_record_offset(name)
            storage = overall_storage[storage_offset:storage_offset + numel]
        else:
            storage = zip_file.get_storage_from_record(name, numel, torch.UntypedStorage)._typed_storage()._untyped_storage
            expected_nbytes = numel * torch._utils._element_size(dtype)
            if storage.nbytes() != expected_nbytes:
                raise RuntimeError(f"Storage size mismatch for {name}: expected {expected_nbytes}, got {storage.nbytes()}")
        # swap here if byteswapping is needed"""
    text, did = replace_once(text, old, new, "CVE-2026-24747/storage-size", ser)
    changed = changed or did
    if changed:
        write_text(ser, text)

    text = read_text(wou)
    changed_u = False
    old = """            elif key[0] == SETITEM[0]:
                (v, k) = (self.stack.pop(), self.stack.pop())
                self.stack[-1][k] = v
            elif key[0] == SETITEMS[0]:
                items = self.pop_mark()
                for i in range(0, len(items), 2):
                    self.stack[-1][items[i]] = items[i + 1]"""
    new = """            elif key[0] == SETITEM[0]:
                (v, k) = (self.stack.pop(), self.stack.pop())
                target = self.stack[-1]
                if type(target) not in (dict, OrderedDict):
                    raise UnpicklingError(
                        f"Unsupported type {type(target).__name__} for SETITEM in weights_only unpickler"
                    )
                target[k] = v
            elif key[0] == SETITEMS[0]:
                items = self.pop_mark()
                target = self.stack[-1]
                if type(target) not in (dict, OrderedDict):
                    raise UnpicklingError(
                        f"Unsupported type {type(target).__name__} for SETITEMS in weights_only unpickler"
                    )
                for i in range(0, len(items), 2):
                    target[items[i]] = items[i + 1]"""
    text, did = replace_once(text, old, new, "CVE-2026-24747/setitem", wou)
    changed_u = changed_u or did
    if changed_u:
        write_text(wou, text)

    status = "patched" if (changed or changed_u) else "already patched"
    print(f"torch {version}: {status}")


def patch_transformers(sp):
    version = transformers_version(sp)
    if version is None:
        print("transformers: not installed, skipping")
        return

    root = sp / "transformers"
    changed_any = False

    # CVE-2026-4372: block internal attn/experts implementation fields from config kwargs.
    cfg = root / "configuration_utils.py"
    if cfg.exists():
        text = read_text(cfg)
        old = """        # Additional attributes without default values
        for key, value in kwargs.items():
            try:
                setattr(self, key, value)"""
        new = """        # Additional attributes without default values
        for _blocked_key in ("_attn_implementation_internal", "_experts_implementation_internal"):
            kwargs.pop(_blocked_key, None)
        for key, value in kwargs.items():
            try:
                setattr(self, key, value)"""
        text, did = replace_optional(text, old, new)
        if did:
            write_text(cfg, text)
            changed_any = True
        elif "_attn_implementation_internal" in text and "for _blocked_key in (\"_attn_implementation_internal\", \"_experts_implementation_internal\"):" not in text:
            print(f"transformers {version}: configuration_utils.py may need CVE-2026-4372 patch (pattern mismatch); review manually")

    # CVE-2026-5241: LightGlue only; apply when present.
    lightglue = root / "models" / "lightglue" / "configuration_lightglue.py"
    if lightglue.exists():
        text = read_text(lightglue)
        changed = False
        old = "        super().__init__(**kwargs)"
        if "trust_remote_code=self.trust_remote_code" in text and "kwargs.pop(\"trust_remote_code\", None)" not in text:
            text = text.replace(old, "        kwargs.pop(\"trust_remote_code\", None)\n        super().__init__(**kwargs)", 1)
            text = text.replace("trust_remote_code=self.trust_remote_code", "trust_remote_code=False")
            changed = True
        if changed:
            write_text(lightglue, text)
            changed_any = True

    # CVE-2026-80047: only when load_custom_generate exists (4.57.0+ range).
    gen = root / "generation" / "utils.py"
    if gen.exists():
        text = read_text(gen)
        if "def load_custom_generate(" in text and "CVE-2026-80047" not in text:
            print(f"transformers {version}: generation/utils.py has load_custom_generate() (CVE-2026-80047 surface); review/patch manually")

    # CVE-2026-145808: transformers serve handlers, only when present.
    for rel in ["cli/serving/server.py", "cli/serving/transcription.py"]:
        p = root / rel
        if not p.exists():
            continue
        text = read_text(p)
        if "Model loading restricted to forced model" in text or "Transcription restricted to forced model" in text:
            continue
        print(f"transformers {version}: {rel} exists (CVE-2026-145808 surface); review/patch manually")

    # CVE-2026-9856: chat template save path traversal. Pattern varies by version; do not guess.
    for rel in ["tokenization_utils_base.py", "processing_utils.py"]:
        p = root / rel
        if not p.exists():
            continue
        text = read_text(p)
        if "_validate_chat_template_output_path" in text:
            continue
        if "chat_template" in text and "save_pretrained" in text:
            print(f"transformers {version}: {rel} has chat_template save path (CVE-2026-9856 surface); verify/patch manually")

    status = "patched" if changed_any else "already patched/no applicable patterns"
    print(f"transformers {version}: {status}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("venvs", nargs="+")
    args = parser.parse_args()

    for venv in args.venvs:
        sp = site_packages(venv)
        print(f"== {venv} ({sp}) ==")
        patch_torch(sp)
        patch_transformers(sp)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
