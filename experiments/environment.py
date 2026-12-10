from importlib import util
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import os

from core.hardware import command, discover
from runtime.export import as_json
from runtime.llm_client import configured
from runtime.toolchain import ExecutionError, Toolchain

def capture(destination=Path("results")):
    profile = discover()
    profile["captured_utc"] = datetime.now(timezone.utc).isoformat()
    for name in ("gcc", "clang", "llvm-as", "cmake", "ninja", "python3", "uv", "node", "npm",
                 "git", "bwrap", "docker", "chromium"):
        profile.setdefault("tools", {})[name] = command(name, "--version")
    profile["tools"]["ffmpeg"] = command("ffmpeg", "-version")
    try:
        profile["tools"]["pdf"] = subprocess.check_output(["pdfinfo", "-v"], stderr=subprocess.STDOUT, text=True, timeout=3).splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        profile["tools"]["pdf"] = "unknown"
    profile["tools"]["clang"] = profile["compiler"]["version"]
    profile["tools"]["browser_automation"] = "Playwright import available" if util.find_spec("playwright") else "unknown"
    profile["allowed_inference"] = {"endpoint_and_model_configured": configured(), "project_key_present": bool(os.getenv("LLM_API_KEY"))}
    try:
        profile["network_probe"] = subprocess.check_output(["curl", "-sS", "--max-time", "8", "-o", "/dev/null",
              "-w", "%{http_code}", "https://api.openai.com/v1/models"], text=True, timeout=9)
    except (subprocess.SubprocessError, OSError):
        profile["network_probe"] = "unknown"
    with TemporaryDirectory(prefix="veloce-env-") as work:
        try:
            Toolchain(work)
            profile["sandbox"] = "bubblewrap namespace and seccomp startup probe succeeded"
        except ExecutionError:
            profile["sandbox"] = "execution blocked"
    profile["tools"]["docker_runtime"] = command("docker", "info", "--format", "{{.ServerVersion}}") if shutil.which("docker") else "unknown"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "environment.json").write_text(as_json(profile))
    return profile

if __name__ == "__main__":
    capture()
