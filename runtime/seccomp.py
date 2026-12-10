"""Native runner policy. Compilation has a distinct namespace and no runtime filter."""
import ctypes as C
import errno
import tempfile

# Allow the dynamic loader, libc process startup and the single-thread harness.
# No socket, child process, namespace, mount, ptrace, or device ioctl calls.
SYSCALLS = """
read write writev close openat fstat newfstatat statx readlink readlinkat access
faccessat faccessat2 pread64 lseek mmap mmap2 mprotect munmap mremap brk madvise
arch_prctl set_tid_address set_robust_list rseq prlimit64 getrlimit getrandom
futex futex_time64 clock_gettime clock_gettime64 gettimeofday sigaltstack
rt_sigaction rt_sigprocmask rt_sigreturn exit exit_group getpid gettid
getuid geteuid getgid getegid execve wait4 waitid
""".split()

def native_filter():
    lib = C.CDLL("libseccomp.so.2")
    lib.seccomp_init.argtypes = [C.c_uint32]
    lib.seccomp_init.restype = C.c_void_p
    lib.seccomp_release.argtypes = [C.c_void_p]
    lib.seccomp_syscall_resolve_name.argtypes = [C.c_char_p]
    lib.seccomp_rule_add.argtypes = [C.c_void_p, C.c_uint32, C.c_int, C.c_uint]
    lib.seccomp_export_bpf.argtypes = [C.c_void_p, C.c_int]
    policy = lib.seccomp_init(0x00050000 | errno.EPERM)
    if not policy:
        raise OSError("Cannot initialize the runtime syscall filter.")
    output = tempfile.TemporaryFile()
    try:
        for syscall in SYSCALLS:
            number = lib.seccomp_syscall_resolve_name(syscall.encode())
            if number >= 0 and lib.seccomp_rule_add(policy, 0x7FFF0000, number, 0):
                raise OSError("Cannot build the runtime syscall filter.")
        if lib.seccomp_export_bpf(policy, output.fileno()):
            raise OSError("Cannot export the runtime syscall filter.")
        output.seek(0)
        return output
    except BaseException:
        output.close()
        raise
    finally:
        lib.seccomp_release(policy)
