#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <random>
#include <vector>

extern "C" void kernel(const float*, const float*, float*, int);
static volatile float observed;
constexpr float guard = 93287.25f;

int main(int argc, char** argv) {
    if (argc != 6) return 2;
    const bool bench = std::strcmp(argv[1], "bench") == 0;
    const int n = std::atoi(argv[2]);
    const bool matrix = std::atoi(argv[3]);
    const unsigned seed = std::strtoul(argv[4], nullptr, 10);
    const int form = std::atoi(argv[5]);
    if (n < 0 || n > 16384 || (matrix && n > 256)) return 2;
    const int count = std::max(1, matrix ? n * n : n);
    std::mt19937 rng(seed);
    std::vector<float> a(count + 16, guard), b(count + 16, guard), out(count + 16, guard);
    float* x = a.data() + 8;
    float* y = b.data() + 8;
    float* z = out.data() + 8;
    for (int i = 0; i < count; ++i) {
        x[i] = (static_cast<int>(rng() % 8193) - 4096) / 1024.f;
        y[i] = (static_cast<int>(rng() % 8193) - 4096) / 1024.f;
        z[i] = -101.f + (i % 13);
        if (form == 1) { x[i] *= 1.e-15f; y[i] *= 1.e12f; }
        if (form == 2 && i % 7 == 0) x[i] = i % 2 ? -0.f : 0.f;
        if (form == 3 && i % 7 == 0) x[i] = std::numeric_limits<float>::infinity();
        if (form == 3 && i % 7 == 1) y[i] = std::numeric_limits<float>::quiet_NaN();
        if (form == 4) { x[i] = i % 2 ? -x[i]*1.e4f : x[i]*1.e-4f; }
        if (form == 5) { x[i] = i % 3 ? x[i] : -0.f; y[i] = i % 5 ? y[i] : 0.f; }
    }
    if (!bench) {
        const auto aa = a, bb = b;
        kernel(x, y, z, n);
        if (form == 5) kernel(x, y, z, n);
        if (std::memcmp(a.data(), aa.data(), a.size() * sizeof(float)) ||
            std::memcmp(b.data(), bb.data(), b.size() * sizeof(float))) return 4;
        for (int i = 0; i < 8; ++i)
            if (out[i] != guard || out[count + 8 + i] != guard) return 5;
        return std::fwrite(z, sizeof(float), count, stdout) == static_cast<size_t>(count) ? 0 : 6;
    }
    const int batch = matrix ? std::clamp(300000 / std::max(1, n*n*n), 2, 250) :
                               std::clamp(300000 / count, 10, 1500);
    auto run = [&]() {
        for (int j = 0; j < batch; ++j) {
            kernel(x, y, z, n);
            observed = z[j % count];
        }
    };
    for (int i = 0; i < 5; ++i) run();
    using Clock = std::chrono::steady_clock;
    for (int i = 0; i < 13; ++i) {
        auto start = Clock::now();
        run();
        double ns = std::chrono::duration<double, std::nano>(Clock::now() - start).count() / batch;
        std::printf("%.6f\n", ns);
    }
}
