# Optional Debian package extraction used by the Cloud build.
if [ -d /workspace/llvm19/usr/lib/llvm-19/bin ] && ! command -v clang++ >/dev/null 2>&1; then
  export VELOCE_LLVM_ROOT=/workspace/llvm19
  export VELOCE_CLANG=/workspace/llvm19/usr/lib/llvm-19/bin/clang++
  export LD_LIBRARY_PATH="/workspace/llvm19/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
