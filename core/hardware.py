import os
import platform
import shutil
import subprocess
from pathlib import Path

def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return "unknown"

def command(*args):
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=3).splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        return "unknown"

def discover():
    processors = []
    for block in read("/proc/cpuinfo").split("\n\n"):
        fields = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
        fields = {k.strip(): v.strip() for k, v in fields.items()}
        if fields:
            processors.append(fields)
    affinity = sorted(os.sched_getaffinity(0))
    visible = [p for p in processors if p.get("processor", "").isdigit() and int(p["processor"]) in affinity]
    common = set.intersection(*(set(p.get("flags", p.get("Features", "")).split()) for p in visible)) if visible else set()
    cache = [dict(type=read(p / "type"), level=read(p / "level"), size=read(p / "size"))
             for p in sorted(Path(f"/sys/devices/system/cpu/cpu{affinity[0]}/cache").glob("index*"))]
    physical = {(p.get("physical id"), p.get("core id")) for p in visible}
    gpu = command("nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits")
    gpu_nodes = list(Path("/dev/dri").glob("renderD*"))
    quota = read("/sys/fs/cgroup/cpu.max")
    thread_budget = len(affinity)
    if len(quota.split()) == 2 and quota.split()[0].isdigit():
        q, period = map(int, quota.split())
        thread_budget = min(thread_budget, max(1, q // period))
    return {
        "architecture": platform.machine(), "os": platform.platform(), "distribution": platform.freedesktop_os_release().get("PRETTY_NAME", "unknown"),
        "cpu": {"model": (visible or processors or [{}])[0].get("model name", "unknown"),
                "physical_cores": len(physical) if physical and all(None not in p for p in physical) else "unknown",
                "logical_cores": len(affinity), "thread_budget": thread_budget, "isa": sorted(common), "cache": cache},
        "gpu": {"available": True if gpu != "unknown" or gpu_nodes else "unknown",
                "model": gpu.split(",")[0] if gpu != "unknown" else "unknown",
                "vram_mb": int(gpu.rsplit(",", 1)[-1]) if gpu.rsplit(",", 1)[-1].strip().isdigit() else "unknown"},
        "compiler": {"name": "Clang", "version": command(os.getenv("VELOCE_CLANG", "clang++"), "--version")},
        "limits": {"cpu_max": quota, "memory_max": read("/sys/fs/cgroup/memory.max"),
                   "pids_max": read("/sys/fs/cgroup/pids.max"),
                   "memory_available": next((line.split(":", 1)[1].strip() for line in read("/proc/meminfo").splitlines() if line.startswith("MemAvailable:")), "unknown"),
                   "storage_available_bytes": shutil.disk_usage(".").free},
    }
