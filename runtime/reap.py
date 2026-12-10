"""Trusted process supervisor for namespace helpers on hosts with a non-reaping PID 1."""
import ctypes
import os
import signal
import subprocess
import sys

PR_SET_CHILD_SUBREAPER = 36

def supervise(arguments, inherited_fds=()):
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "Could not establish Linux child subreaper")
    child = None
    cancelled = False

    def terminate(_number, _frame):
        nonlocal cancelled
        cancelled = True
        if child is not None:
            child.kill()

    signal.signal(signal.SIGTERM, terminate)
    child = subprocess.Popen(arguments, pass_fds=inherited_fds)
    if cancelled:
        child.kill()
    status = child.wait()
    while True:
        try:
            os.waitpid(-1, 0)
        except ChildProcessError:
            break
        except InterruptedError:
            continue
    return status if status >= 0 else 128 - status

if __name__ == "__main__":
    separator = sys.argv.index("--")
    sys.exit(supervise(sys.argv[separator+1:], tuple(map(int, sys.argv[1:separator]))))
