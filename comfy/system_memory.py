import os

import psutil


def _read_int(path):
    try:
        with open(path, "r") as f:
            value = f.read().strip()
    except OSError:
        return None
    if not value or value == "max":
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _cgroup_v2_limits():
    try:
        with open("/proc/self/cgroup", "r") as f:
            entries = f.read().splitlines()
    except OSError:
        return None, None

    rel = None
    for line in entries:
        if line.startswith("0::"):
            rel = line.split("::", 1)[1].strip().lstrip("/")
            break
    if rel is None:
        return None, None

    root = "/sys/fs/cgroup"
    cur = os.path.normpath(os.path.join(root, rel)) if rel else root
    host_total = psutil.virtual_memory().total

    best_limit = None
    best_current = None
    best_headroom = None
    while cur.startswith(root):
        mem_max = _read_int(os.path.join(cur, "memory.max"))
        mem_cur = _read_int(os.path.join(cur, "memory.current"))
        if mem_max is not None and 0 < mem_max < host_total and mem_cur is not None:
            headroom = max(0, mem_max - mem_cur)
            if best_headroom is None or headroom < best_headroom:
                best_limit = mem_max
                best_current = mem_cur
                best_headroom = headroom
        if cur == root:
            break
        cur = os.path.dirname(cur)
    return best_limit, best_current


def _cgroup_v1_limits():
    host_total = psutil.virtual_memory().total
    mem_max = _read_int("/sys/fs/cgroup/memory/memory.limit_in_bytes")
    mem_cur = _read_int("/sys/fs/cgroup/memory/memory.usage_in_bytes")
    if mem_max is not None and 0 < mem_max < host_total and mem_cur is not None:
        return mem_max, mem_cur
    return None, None


def _cgroup_limits():
    limit, current = _cgroup_v2_limits()
    if limit is not None:
        return limit, current
    return _cgroup_v1_limits()


def cgroup_memory_limit():
    limit, _ = _cgroup_limits()
    return limit


def virtual_memory_total():
    host_total = psutil.virtual_memory().total
    limit, _ = _cgroup_limits()
    if limit is not None:
        return min(host_total, limit)
    return host_total


def virtual_memory_available():
    vm = psutil.virtual_memory()
    limit, current = _cgroup_limits()
    if limit is not None and current is not None:
        return min(vm.available, max(0, limit - current))
    return vm.available
