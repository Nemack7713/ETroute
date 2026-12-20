#include "etroute/native_supervisor.h"
#include <cerrno>
#include <chrono>
#include <csignal>
#include <filesystem>
#include <iostream>
#include <sys/wait.h>
#include <unistd.h>

using S = etroute::SpawnStage;
using R = etroute::NativeRunResult;
namespace {
enum class Fault { Normal, StallRecord, Pending, Interrupted, DeniedKill,
                   ReadFailure, LostChild, GroupRemains, StopRecord };
Fault fault = Fault::Normal;
pid_t owner = -1, target = -1;
int waits = 0, signals = 0;
bool reaped = false;
}
extern "C" pid_t __real_waitpid(pid_t, int*, int);
extern "C" int __real_kill(pid_t, int);
extern "C" ssize_t __real_write(int, const void*, size_t);
extern "C" ssize_t __wrap_write(int fd, const void* data, size_t size) {
    if (getpid() != owner && size == 2 * sizeof(int)) {
        if (fault == Fault::ReadFailure) {
            auto n = __real_write(fd, data, 1);
            if (n == 1) _exit(127);
            return n;
        }
        if (fault == Fault::StallRecord || fault == Fault::StopRecord ||
            fault == Fault::DeniedKill) {
            const auto n = __real_write(fd, data, size);
            usleep(5000000);
            return n;
        }
    }
    return __real_write(fd, data, size);
}
extern "C" pid_t __wrap_waitpid(pid_t pid, int* status, int options) {
    if (getpid() == owner && pid > 0) {
        target = pid;
        ++waits;
        if (options != WNOHANG) { errno = EINVAL; return -1; }
        if (fault == Fault::Pending || fault == Fault::ReadFailure) return 0;
        if (fault == Fault::Interrupted) { errno = EINTR; return -1; }
        if (fault == Fault::LostChild) { errno = ECHILD; return -1; }
    }
    auto n = __real_waitpid(pid, status, options);
    if (getpid() == owner && n == pid) reaped = true;
    return n;
}
extern "C" int __wrap_kill(pid_t pid, int sig) {
    if (getpid() == owner) {
        if (sig != 0) ++signals;
        if (fault == Fault::DeniedKill && sig == SIGKILL) { errno = EPERM; return -1; }
        if (fault == Fault::GroupRemains && sig == 0 && pid == -target && reaped)
            return 0; // simulate still-present (e.g. zombie-only) group
    }
    return __real_kill(pid, sig);
}
namespace {
void fixture_cleanup() {
    // Only the test harness bypasses wrappers, for its own direct child.
    if (target <= 0 || reaped) return;
    int status = 0;
    auto n = __real_waitpid(target, &status, WNOHANG);
    if (n == 0) {
        __real_kill(target, SIGKILL);
        while (__real_waitpid(target, &status, 0) < 0 && errno == EINTR) {}
    }
}
bool run_case(int i) {
    owner = getpid();
    target = -1; waits = signals = 0; reaped = false;
    auto root = std::filesystem::temp_directory_path() /
        ("etroute-bounded-reap-" + std::to_string(owner));
    if (!std::filesystem::create_directory(root)) return false;
    etroute::PreparedProcess p;
    p.executable = (root / "absent").string(); p.argv = {p.executable};
    p.working_directory = root.string();
    p.stdout_path = (root / "out").string(); p.stderr_path = (root / "err").string();
    p.timeout_ms = 3000; p.terminate_grace_ms = 20;
    switch(i) {
        case 2: case 3: case 9: fault = Fault::StallRecord; break;
        case 4: case 12: fault = Fault::LostChild; break;
        case 5: fault = Fault::Interrupted; p.timeout_ms = 80; break;
        case 6: case 8: case 14: fault = Fault::Pending; p.timeout_ms = 80; break;
        case 7: fault = Fault::DeniedKill; p.timeout_ms = 80; break;
        case 10: fault = Fault::ReadFailure; break;
        case 11: fault = Fault::StopRecord; break;
        case 13: fault = Fault::GroupRemains; break;
        default: fault = Fault::Normal;
    }
    const R r = etroute::run_process(p, []{ return fault == Fault::StopRecord && waits >= 1; });
    bool ok = false;
    switch (i) {
        case 0: ok = r.stage == S::Execve && r.exit_code == 127 && r.spawn_errno == ENOENT; break;
        case 1: ok = r.duration_ms < 500 && reaped; break;
        case 2: ok = r.signal == SIGKILL && reaped && signals > 0; break;
        case 3: ok = r.duration_ms >= 900 && r.duration_ms < 2500 && reaped; break;
        case 4: ok = r.stage == S::CleanupUnconfirmed && r.spawn_errno == ECHILD && r.duration_ms < 500; break;
        case 5: ok = r.stage == S::CleanupUnconfirmed && r.spawn_errno == ETIMEDOUT && r.duration_ms < 2000 && waits > 10; break;
        case 6: ok = r.stage == S::CleanupUnconfirmed && !reaped && r.duration_ms < 2000; break;
        case 7: ok = r.stage == S::CleanupUnconfirmed && r.spawn_errno == EPERM && signals > 0; break;
        case 8: ok = r.stage == S::CleanupUnconfirmed && r.spawn_errno == ETIMEDOUT && r.timed_out; break;
        case 9: ok = r.stage == S::Execve && r.spawn_errno == ENOENT && r.signal == SIGKILL; break;
        case 10: ok = r.stage == S::CleanupUnconfirmed && r.spawn_errno == ETIMEDOUT; break;
        case 11: ok = r.stage == S::Cancelled && !r.timed_out && r.signal == SIGKILL && r.duration_ms < 500; break;
        case 12: ok = r.stage == S::CleanupUnconfirmed && signals == 0; break;
        case 13: ok = reaped && r.stage == S::CleanupUnconfirmed && r.spawn_errno == EBUSY; break;
        case 14: {
            const int before = waits;
            p.stdout_path = (root / "blocked-out").string();
            const R next = etroute::run_process(p);
            ok = r.stage == S::CleanupUnconfirmed && next.stage == S::CleanupUnconfirmed &&
                 next.spawn_errno == EBUSY && waits == before && !std::filesystem::exists(p.stdout_path);
            break;
        }
    }
    fixture_cleanup();
    std::filesystem::remove_all(root);
    std::cout << " stage=" << static_cast<int>(r.stage) << " errno=" << r.spawn_errno
              << " ms=" << r.duration_ms << " waits=" << waits << std::endl;
    return ok;
}
}
int main() {
    const char* names[] = {
        "prompt exit status", "prompt exit latency", "complete stalled record killed",
        "stalled record bounded", "ECHILD reported promptly",
        "repeated EINTR bounded", "simulated unreapable child", "SIGKILL failure visible",
        "timeout cleanup errno", "original failure retained after confirmed cleanup",
        "read failure with uncertain cleanup", "Stop during failure reaping",
        "no numeric signal after ECHILD", "residual group not confirmed clean",
        "subsequent launch blocked before side effects"
    };
    int failures = 0;
    for (int i = 0; i < 15; ++i) {
        const pid_t pid = fork();
        if (pid == 0) _exit(run_case(i) ? 0 : 1);
        int status = 0;
        const bool ok = pid > 0 && __real_waitpid(pid, &status, 0) == pid &&
                        WIFEXITED(status) && WEXITSTATUS(status) == 0;
        std::cout << (ok ? "PASS " : "FAIL ") << names[i] << std::endl;
        if (!ok) ++failures;
    }
    std::cout << "CHECKS=15 FAILURES=" << failures << std::endl;
    return failures ? 1 : 0;
}
