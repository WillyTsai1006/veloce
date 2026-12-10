"""Linux namespace runner. Runs without the application environment or host home."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from runtime.seccomp import native_filter

class ExecutionError(RuntimeError):
    def __init__(self, message, status="EXECUTION_FAILED"):
        super().__init__(message)
        self.status = status

class Toolchain:
    def __init__(self, work, timeout=8, deadline=None):
        self.work = Path(work).resolve()
        self.timeout = timeout
        self.deadline = deadline if deadline is not None else time.monotonic() + 180
        self.taskset = shutil.which("taskset")
        allowed = sorted(os.sched_getaffinity(0))
        self.bench_cpu = allowed[0] if self.taskset and allowed else None
        clang = shutil.which(os.getenv("VELOCE_CLANG", "clang++"))
        if not clang or not shutil.which("bwrap") or not shutil.which("prlimit"):
            raise ExecutionError("Clang, bubblewrap and prlimit are required.", "EXECUTION_BLOCKED")
        self.clang = clang
        self.bundle = os.getenv("VELOCE_LLVM_ROOT")
        self.env = {"PATH": "/usr/bin:/bin", "LANG": "C", "HOME": "/tmp", "TMPDIR": "/tmp"}
        self.boundary = ["bwrap", "--unshare-all", "--unshare-user", "--disable-userns", "--new-session", "--die-with-parent", "--cap-drop", "ALL",
                         "--clearenv", "--dev", "/dev", "--size", "67108864", "--tmpfs", "/tmp", "--chdir", "/tmp"]
        for key, value in self.env.items():
            self.boundary += ["--setenv", key, value]
        for mount in ["/lib", "/lib64", "/usr/lib", "/usr/lib64", "/etc/ld.so.cache"]:
            if Path(mount).exists():
                self.boundary += ["--ro-bind", mount, mount]
        self.compiler_mounts = []
        for mount in ["/usr/bin", "/usr/include", "/usr/libexec", "/usr/local/include", "/usr/local/lib", "/usr/local/bin"]:
            if Path(mount).exists() and mount != "/usr/local/bin":
                self.compiler_mounts += ["--ro-bind", mount, mount]
        if self.bundle:
            bundle = str(Path(self.bundle).resolve())
            self.compiler_mounts += ["--ro-bind", bundle, bundle,
                                     "--setenv", "LD_LIBRARY_PATH", bundle + "/usr/lib/x86_64-linux-gnu"]
        try:
            self._run(["/usr/bin/true"], self.compiler_mounts, restricted=True)
        except (OSError, ExecutionError) as error:
            raise ExecutionError(f"Namespace setup failed: {error}", "EXECUTION_BLOCKED") from error

    def _run(self, args, mounts, restricted=False, benchmark=False):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ExecutionError("Pipeline wall-time budget exhausted.", "TIMEOUT")
        command = ["prlimit", "--cpu=20", "--as=2147483648", "--fsize=16777216",
                   "--nofile=96", "--core=0", "--", *self.boundary, *mounts]
        if benchmark and self.bench_cpu is not None:
            command = [self.taskset, "-c", str(self.bench_cpu), *command]
        supervisor = [sys.executable, str(Path(__file__).with_name("reap.py"))]
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            if restricted:
                with native_filter() as policy:
                    fd = policy.fileno()
                    process = subprocess.Popen([*supervisor, str(fd), "--", *command, "--seccomp", str(fd), "--", *args],
                                               cwd=self.work, env=self.env, stdin=subprocess.DEVNULL,
                                               stdout=stdout, stderr=stderr, pass_fds=(fd,), start_new_session=True)
            else:
                process = subprocess.Popen([*supervisor, "--", *command, "--", *args], cwd=self.work, env=self.env,
                                           stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, start_new_session=True)
            try:
                process.wait(timeout=min(self.timeout, remaining))
            except subprocess.TimeoutExpired as error:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
                raise ExecutionError("Sandbox wall timeout.", "TIMEOUT") from error
            stderr.seek(0)
            diagnostics = stderr.read(12000).decode(errors="replace").replace("/work/", "")
            if process.returncode:
                raise ExecutionError(diagnostics.strip() or f"Native exit {process.returncode}",
                                     "EXECUTION_BLOCKED" if diagnostics.lstrip().startswith("bwrap:") else "EXECUTION_FAILED")
            stdout.seek(0)
            return stdout.read(16 * 1024 * 1024), diagnostics

    def inspect(self, args):
        try:
            return self._run([self.clang, *args], [*self.compiler_mounts, "--bind", str(self.work), "/work"])
        except ExecutionError as error:
            raise ExecutionError(str(error), "COMPILE_FAILED" if error.status == "EXECUTION_FAILED" else error.status) from error

    def compile(self, args):
        return self.inspect(args)[1]

    def execute(self, executable, *args):
        return self._run(["/kernel-probe", *map(str, args)],
                         ["--ro-bind", str(self.work / executable), "/kernel-probe"], restricted=True, benchmark=bool(args and args[0] == "bench"))[0]
