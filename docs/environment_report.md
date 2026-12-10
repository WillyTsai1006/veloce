# Cloud 環境報告

完整機器讀取結果見 [environment.json](../results/environment.json)。

| 項目 | 實際觀察 |
| --- | --- |
| OS / ISA | Debian GNU/Linux 13 (trixie)，Linux 6.18.64，x86_64 |
| CPU | AMD EPYC 7763。Affinity 可用 3 logical / 3 physical cores，cgroup CPU 配額為 2 cores。機器型號中的 64-Core 代表實體 CPU 型號。 |
| SIMD 與快取 | AVX、AVX2、FMA；可用 CPU 指令集未觀察到 AVX-512F。L1D 32 KiB、L2 512 KiB、L3 32 MiB，由 sysfs 回報。 |
| 記憶體與磁碟 | cgroup 記憶體上限 8 GiB。即時剩餘記憶體和磁碟容量見 JSON。 |
| GPU | unknown。GPU 型號、VRAM 未獲得可驗證探測值。 |
| Native tools | Clang 19.1.7、GCC 14.2.0、bubblewrap 0.12.0、Git 2.56.1。LLVM IR 由 Clang CLI 生成。獨立 llvm-as、CMake、Ninja 為 unknown。 |
| 應用工具 | Python 3.12.14、uv、Node.js 24、npm 11、Chromium 156、Playwright；另驗證 PDF 產生及轉檔，FFmpeg 做 MP4。 |
| 隔離 | 使用者空間 Clang 套件解包。bubblewrap namespace + libseccomp 啟動及實際執行成功。Docker CLI / daemon 有回應，產品流程使用 bubblewrap。 |
| AI | 對 OpenAI API 的無認證唯讀 probe 回傳 HTTP 401，證明端點可達。環境無 Veloce provider 設定或授權憑證。 |
