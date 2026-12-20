#include "etroute/native_supervisor.h"
#include <cerrno>
#include <chrono>
#include <filesystem>
#include <iostream>
#include <string>
#include <unistd.h>

using namespace std::chrono_literals;
namespace {
enum class Fault { None, PartialStall, EmptyStall, Split, Truncated, RetryReads };
Fault fault = Fault::None;
bool received = false;
int retries = 0;
pid_t parent = 0;
int failures = 0;
void check(bool ok, const char* name, const etroute::NativeRunResult& r) {
    std::cout << name << ": " << (ok ? "PASS" : "FAIL")
              << " stage=" << static_cast<int>(r.stage)
              << " errno=" << r.spawn_errno << " ms=" << r.duration_ms
              << " timeout=" << r.timed_out << std::endl;
    if (!ok) ++failures;
}
}
extern "C" ssize_t __real_write(int, const void*, size_t);
extern "C" ssize_t __real_read(int, void*, size_t);
extern "C" ssize_t __wrap_write(int fd, const void* data, size_t size) {
    // Only inject into the forked child's fixed-size launcher failure record.
    if (getpid() != parent && size == 2 * sizeof(int)) {
        if (fault == Fault::EmptyStall) usleep(700000);
        if (fault == Fault::PartialStall || fault == Fault::Split || fault == Fault::Truncated) {
            const auto n = __real_write(fd, data, 1);
            if (n != 1) return n;
            if (fault == Fault::Truncated) _exit(127);
            usleep(fault == Fault::PartialStall ? 700000 : 20000);
            return n; // production writer retries the remaining bytes
        }
    }
    return __real_write(fd, data, size);
}
extern "C" ssize_t __wrap_read(int fd, void* data, size_t size) {
    if (getpid() == parent && fault == Fault::RetryReads && retries < 2) {
        errno = retries++ == 0 ? EINTR : EAGAIN;
        return -1;
    }
    const auto n = __real_read(fd, data, size);
    if (getpid() == parent && n > 0) received = true;
    return n;
}
int main() {
    parent = getpid();
    const auto root = std::filesystem::temp_directory_path() /
        ("etroute-launch-error-pipe-" + std::to_string(parent));
    if (!std::filesystem::create_directory(root)) return 2;
    etroute::PreparedProcess p;
    p.executable = (root / "absent").string();
    p.argv = {p.executable};
    p.working_directory = root.string();
    p.stdout_path = (root / "out").string();
    p.stderr_path = (root / "err").string();
    p.terminate_grace_ms = 30;
    p.timeout_ms = 120;
    using S = etroute::SpawnStage;

    fault = Fault::PartialStall;
    auto r = etroute::run_process(p);
    check(r.stage == S::TimeoutKill && r.timed_out && r.duration_ms < 600,
          "partial record deadline", r);

    fault = Fault::EmptyStall;
    r = etroute::run_process(p);
    check(r.stage == S::TimeoutKill && r.timed_out && r.duration_ms < 600,
          "empty pipe deadline", r);

    fault = Fault::PartialStall;
    received = false;
    p.timeout_ms = 2000;
    r = etroute::run_process(p, [] { return received; });
    check(received && r.stage == S::Cancelled && !r.timed_out && r.duration_ms < 600,
          "Stop after partial record", r);

    fault = Fault::Split;
    r = etroute::run_process(p);
    check(r.stage == S::Execve && r.spawn_errno == ENOENT && !r.timed_out,
          "complete split failure record", r);

    fault = Fault::Truncated;
    r = etroute::run_process(p);
    check(r.stage == S::ErrorPipe && r.spawn_errno == EPROTO,
          "truncated record EOF", r);

    fault = Fault::RetryReads;
    retries = 0;
    r = etroute::run_process(p);
    check(retries == 2 && r.stage == S::Execve && r.spawn_errno == ENOENT,
          "EINTR and EAGAIN retry", r);

    fault = Fault::None;
    r = etroute::run_process(p);
    check(r.stage == S::Execve && r.spawn_errno == ENOENT, "ordinary exec failure", r);

    p.executable = "/bin/true";
    p.argv = {p.executable};
    r = etroute::run_process(p);
    check(r.succeeded(), "successful exec EOF", r);
    std::filesystem::remove_all(root); // test-owned temporary directory only
    std::cout << "CHECKS=8 FAILURES=" << failures << std::endl;
    return failures ? 1 : 0;
}
