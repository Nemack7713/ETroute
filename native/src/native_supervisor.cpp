#include "etroute/native_supervisor.h"

#include <cerrno>
#include <chrono>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <limits>
#include <thread>
#include <vector>

namespace etroute {
namespace {

using Clock = std::chrono::steady_clock;

// Sticky process-local admission barrier. Java/Kotlin must also persist
// uncertainty before allowing another session (including after process death).
std::atomic<bool> cleanup_uncertain{false};
constexpr std::int64_t kReapBoundMs = 1000;
constexpr std::int64_t kGroupBoundMs = 500;

struct ChildFailure {
    int stage;
    int error;
};

enum class ErrorPipeRead {
    ExecSucceeded,
    ChildFailed,
    ReadFailed,
    Cancelled,
    TimedOut,
};

std::int64_t elapsed_ms(const Clock::time_point started) noexcept {
    return std::chrono::duration_cast<std::chrono::milliseconds>(
        Clock::now() - started
    ).count();
}

bool is_absolute_path(const std::string& value) noexcept {
    return !value.empty() && value.front() == '/';
}

std::vector<char*> build_pointer_vector(const std::vector<std::string>& values) {
    std::vector<char*> result;
    result.reserve(values.size() + 1);
    for (const auto& value : values) {
        result.push_back(const_cast<char*>(value.c_str()));
    }
    result.push_back(nullptr);
    return result;
}

int open_output_file(const std::string& path) noexcept {
    return ::open(path.c_str(), O_CREAT | O_WRONLY | O_TRUNC | O_CLOEXEC, 0600);
}

bool apply_limit(const int resource, const std::uint64_t requested) noexcept {
    if (requested == 0) return true;
    const auto capped = std::min<std::uint64_t>(
        requested,
        static_cast<std::uint64_t>(std::numeric_limits<rlim_t>::max())
    );
    const rlimit value{static_cast<rlim_t>(capped), static_cast<rlim_t>(capped)};
    return ::setrlimit(resource, &value) == 0;
}

[[noreturn]] void child_fail(
    const int error_fd,
    const SpawnStage stage,
    const int error,
    const int exit_code
) noexcept {
    const ChildFailure failure{
        static_cast<int>(stage),
        error,
    };

    const auto* bytes = reinterpret_cast<const char*>(&failure);
    std::size_t offset = 0;

    while (offset < sizeof(failure)) {
        const ssize_t written = ::write(
            error_fd,
            bytes + offset,
            sizeof(failure) - offset
        );

        if (written > 0) {
            offset += static_cast<std::size_t>(written);
            continue;
        }

        if (written < 0 && errno == EINTR) {
            continue;
        }

        break;
    }

    _exit(exit_code);
}

ErrorPipeRead read_child_failure(
    const int error_fd,
    ChildFailure& failure,
    int& read_error,
    const Clock::time_point started,
    const std::int64_t timeout_ms,
    const std::function<bool()>& cancelled
) noexcept {
    auto* bytes = reinterpret_cast<char*>(&failure);
    std::size_t offset = 0;

    while (offset < sizeof(failure)) {
        if (cancelled && cancelled()) return ErrorPipeRead::Cancelled;
        const auto elapsed = elapsed_ms(started);
        if (elapsed >= timeout_ms) return ErrorPipeRead::TimedOut;

        // Poll on every iteration, including after a short read or EINTR.
        pollfd descriptor{error_fd, POLLIN, 0};
        const auto interval = static_cast<int>(
            std::min<std::int64_t>(10, timeout_ms - elapsed)
        );
        const int ready = ::poll(&descriptor, 1, interval);
        if (ready == 0 || (ready < 0 && errno == EINTR)) continue;
        if (ready < 0) {
            read_error = errno;
            return ErrorPipeRead::ReadFailed;
        }
        if (descriptor.revents & POLLNVAL) {
            read_error = EBADF;
            return ErrorPipeRead::ReadFailed;
        }

        // Recheck after poll so readiness never bypasses Stop or the deadline.
        if (cancelled && cancelled()) return ErrorPipeRead::Cancelled;
        if (elapsed_ms(started) >= timeout_ms) return ErrorPipeRead::TimedOut;
        const ssize_t count = ::read(
            error_fd,
            bytes + offset,
            sizeof(failure) - offset
        );

        if (count > 0) {
            offset += static_cast<std::size_t>(count);
            continue;
        }

        if (count == 0) {
            if (offset == 0) {
                return ErrorPipeRead::ExecSucceeded;
            }
            read_error = EPROTO;
            return ErrorPipeRead::ReadFailed;
        }

        if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) {
            continue;
        }

        read_error = errno;
        return ErrorPipeRead::ReadFailed;
    }

    return ErrorPipeRead::ChildFailed;
}

void decode_wait_status(
    NativeRunResult& result,
    const int status,
    const bool status_valid
) noexcept {
    if (!status_valid) return;
    if (WIFEXITED(status)) result.exit_code = WEXITSTATUS(status);
    if (WIFSIGNALED(status)) result.signal = WTERMSIG(status);
}

bool process_group_exists(const pid_t pid) noexcept {
    return ::kill(-pid, 0) == 0 || errno != ESRCH;
}

// Never address an individual PID once its ownership has been lost/reaped.
int signal_process_group(const pid_t pid, const int sig, const bool leader_owned) noexcept {
    if (::kill(-pid, sig) == 0) return 0;
    const int group_error = errno;
    if (group_error != ESRCH) return group_error;
    if (!leader_owned) return 0;
    if (::kill(pid, sig) == 0 || errno == ESRCH) return 0;
    return errno;
}

enum class ReapState { Reaped, Pending, Interrupted, Failed };

ReapState reap_once(const pid_t pid, int& status, bool& valid, int& error) noexcept {
    const pid_t waited = ::waitpid(pid, &status, WNOHANG);
    if (waited == pid) {
        valid = true;
        return ReapState::Reaped;
    }
    if (waited == 0) return ReapState::Pending;
    if (errno == EINTR) return ReapState::Interrupted;
    error = errno;
    return ReapState::Failed;
}

// Each waitpid is nonblocking; EINTR also returns through the deadline check.
bool reap_bounded(
    const pid_t pid, const std::int64_t bound_ms,
    int& status, bool& valid, int& error,
    const std::function<bool()>& cancelled = {}
) noexcept {
    const auto started = Clock::now();
    while (true) {
        if (cancelled && cancelled()) { error = ECANCELED; return false; }
        const auto elapsed = elapsed_ms(started);
        if (elapsed >= bound_ms) { error = ETIMEDOUT; return false; }
        const auto state = reap_once(pid, status, valid, error);
        if (state == ReapState::Reaped) return true;
        if (state == ReapState::Failed) return false;
        std::this_thread::sleep_for(std::chrono::milliseconds(
            std::min<std::int64_t>(5, bound_ms - elapsed)));
    }
}

void retain_cleanup_uncertainty(NativeRunResult& result, const int error) noexcept {
    cleanup_uncertain.store(true, std::memory_order_seq_cst);
    result.stage = SpawnStage::CleanupUnconfirmed;
    result.spawn_errno = error != 0 ? error : EBUSY;
}

// No signal after waitpid reports ECHILD/other ownership uncertainty.
int terminate_process_group(
    const pid_t pid, const std::int64_t grace_ms,
    int& status, bool& valid, const bool force = false
) noexcept {
    int error = 0;
    // Establish ownership before signaling any numeric PID. An interrupted
    // ownership check is not proof of loss: retry within the reap bound.
    if (!valid) {
        const auto start = Clock::now();
        while (true) {
            const auto state = reap_once(pid, status, valid, error);
            if (state == ReapState::Failed) return error;
            if (state != ReapState::Interrupted) break;
            if (elapsed_ms(start) >= kReapBoundMs) return ETIMEDOUT;
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
        }
    }
    if (valid && !process_group_exists(pid)) return 0;

    if (!force) {
        error = signal_process_group(pid, SIGTERM, !valid);
        if (error != 0) return error;
        const auto started = Clock::now();
        while (elapsed_ms(started) < grace_ms) {
            if (!valid) {
                const auto state = reap_once(pid, status, valid, error);
                if (state == ReapState::Failed) return error;
            }
            if (valid && !process_group_exists(pid)) return 0;
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
        }
    }

    error = signal_process_group(pid, SIGKILL, !valid);
    if (error != 0) return error;
    if (!valid && !reap_bounded(pid, kReapBoundMs, status, valid, error)) return error;

    const auto started = Clock::now();
    while (process_group_exists(pid) && elapsed_ms(started) < kGroupBoundMs) {
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    return process_group_exists(pid) ? EBUSY : 0;
}

}  // namespace

NativeRunResult run_process(const PreparedProcess& process) noexcept {
    return run_process(process, {});
}

NativeRunResult run_process(
    const PreparedProcess& process, const std::function<bool()>& cancelled
) noexcept {
    NativeRunResult result{};
    const auto started = Clock::now();

    if (cleanup_uncertain.load(std::memory_order_seq_cst)) {
        result.stage = SpawnStage::CleanupUnconfirmed;
        result.spawn_errno = EBUSY;
        return result;
    }

    if (!is_absolute_path(process.executable) ||
        process.argv.empty() ||
        process.argv.front() != process.executable ||
        !is_absolute_path(process.working_directory) ||
        !is_absolute_path(process.stdout_path) ||
        !is_absolute_path(process.stderr_path) ||
        process.timeout_ms <= 0 ||
        process.terminate_grace_ms < 0) {
        result.stage = SpawnStage::InvalidArgument;
        result.spawn_errno = EINVAL;
        result.duration_ms = elapsed_ms(started);
        return result;
    }

    if (cancelled && cancelled()) {
        result.stage = SpawnStage::Cancelled;
        result.duration_ms = elapsed_ms(started);
        return result;
    }

    auto argv = build_pointer_vector(process.argv);
    auto envp = build_pointer_vector(process.envp);

    const int stdout_fd = open_output_file(process.stdout_path);
    if (stdout_fd < 0) {
        result.stage = SpawnStage::OpenStdout;
        result.spawn_errno = errno;
        result.duration_ms = elapsed_ms(started);
        return result;
    }

    const int stderr_fd = open_output_file(process.stderr_path);
    if (stderr_fd < 0) {
        result.stage = SpawnStage::OpenStderr;
        result.spawn_errno = errno;
        ::close(stdout_fd);
        result.duration_ms = elapsed_ms(started);
        return result;
    }

    int error_pipe[2] = {-1, -1};
    if (::pipe2(error_pipe, O_CLOEXEC) != 0) {
        result.stage = SpawnStage::ErrorPipe;
        result.spawn_errno = errno;
        ::close(stdout_fd);
        ::close(stderr_fd);
        result.duration_ms = elapsed_ms(started);
        return result;
    }

    // Only the parent read end is nonblocking; child failure writes keep
    // their existing blocking/atomic pipe semantics.
    const int flags = ::fcntl(error_pipe[0], F_GETFL);
    if (flags < 0 || ::fcntl(error_pipe[0], F_SETFL, flags | O_NONBLOCK) < 0) {
        result.stage = SpawnStage::ErrorPipe;
        result.spawn_errno = errno;
        ::close(error_pipe[0]);
        ::close(error_pipe[1]);
        ::close(stdout_fd);
        ::close(stderr_fd);
        result.duration_ms = elapsed_ms(started);
        return result;
    }

    // Admission linearization: calls admitted before a concurrent quarantine
    // may finish, but subsequent calls cannot create a new child.
    if (cleanup_uncertain.load(std::memory_order_seq_cst)) {
        ::close(error_pipe[0]);
        ::close(error_pipe[1]);
        ::close(stdout_fd);
        ::close(stderr_fd);
        result.stage = SpawnStage::CleanupUnconfirmed;
        result.spawn_errno = EBUSY;
        result.duration_ms = elapsed_ms(started);
        return result;
    }

    const pid_t pid = ::fork();
    if (pid < 0) {
        result.stage = SpawnStage::Fork;
        result.spawn_errno = errno;
        ::close(error_pipe[0]);
        ::close(error_pipe[1]);
        ::close(stdout_fd);
        ::close(stderr_fd);
        result.duration_ms = elapsed_ms(started);
        return result;
    }

    if (pid == 0) {
        ::close(error_pipe[0]);

        if (::setpgid(0, 0) != 0) {
            const int error = errno;
            child_fail(error_pipe[1], SpawnStage::Setpgid, error, 121);
        }

        // RLIMIT_AS is strictly opt-in. A zero value intentionally means
        // "do not modify the inherited virtual-address-space limit". On
        // 64-bit Android a RAM-derived virtual-address cap can cause Bionic/
        // Scudo startup to abort even for small executables.
        if (!apply_limit(RLIMIT_CPU, process.limits.cpu_seconds) ||
            !apply_limit(RLIMIT_NOFILE, process.limits.max_open_files) ||
            !apply_limit(RLIMIT_FSIZE, process.limits.max_file_bytes) ||
            !apply_limit(RLIMIT_AS, process.limits.max_address_space_bytes)) {
            const int error = errno;
            child_fail(error_pipe[1], SpawnStage::ResourceLimit, error, 122);
        }

        if (::chdir(process.working_directory.c_str()) != 0) {
            const int error = errno;
            child_fail(error_pipe[1], SpawnStage::Chdir, error, 123);
        }

        if (::dup2(stdout_fd, STDOUT_FILENO) < 0) {
            const int error = errno;
            child_fail(error_pipe[1], SpawnStage::Dup2Stdout, error, 124);
        }

        if (::dup2(stderr_fd, STDERR_FILENO) < 0) {
            const int error = errno;
            child_fail(error_pipe[1], SpawnStage::Dup2Stderr, error, 124);
        }

        ::close(stdout_fd);
        ::close(stderr_fd);

        ::execve(process.executable.c_str(), argv.data(), envp.data());

        const int error = errno;
        child_fail(error_pipe[1], SpawnStage::Execve, error, 127);
    }

    ::close(error_pipe[1]);
    ::close(stdout_fd);
    ::close(stderr_fd);

    (void)::setpgid(pid, pid);

    ChildFailure failure{};
    int pipe_error = 0;
    const auto pipe_state = read_child_failure(
        error_pipe[0], failure, pipe_error, started, process.timeout_ms, cancelled
    );
    ::close(error_pipe[0]);

    int status = 0;
    bool status_valid = false;
    auto finish = [&]() noexcept {
        decode_wait_status(result, status, status_valid);
        result.duration_ms = elapsed_ms(started);
        return result;
    };
    auto cleanup = [&](const bool force = false) noexcept {
        const int error = terminate_process_group(
            pid, process.terminate_grace_ms, status, status_valid, force);
        if (error != 0 || !status_valid) retain_cleanup_uncertainty(result, error);
    };
    auto mark_stop = [&](const bool stop) noexcept {
        result.stage = stop ? SpawnStage::Cancelled : SpawnStage::TimeoutKill;
        result.timed_out = !stop;
        result.spawn_errno = 0;
    };

    if (pipe_state == ErrorPipeRead::Cancelled || pipe_state == ErrorPipeRead::TimedOut) {
        mark_stop(pipe_state == ErrorPipeRead::Cancelled);
        cleanup();
        return finish();
    }

    if (pipe_state == ErrorPipeRead::ChildFailed) {
        result.stage = static_cast<SpawnStage>(failure.stage);
        result.spawn_errno = failure.error;
        int wait_error = 0;
        const auto remaining = std::max<std::int64_t>(0, process.timeout_ms - elapsed_ms(started));
        if (!reap_bounded(pid, std::min(kReapBoundMs, remaining),
                          status, status_valid, wait_error, cancelled)) {
            if (wait_error != ETIMEDOUT && wait_error != ECANCELED) {
                retain_cleanup_uncertainty(result, wait_error);
                return finish();
            }
            if (wait_error == ECANCELED || elapsed_ms(started) >= process.timeout_ms) {
                mark_stop(wait_error == ECANCELED);
            }
            cleanup(true);
        } else if (process_group_exists(pid)) {
            cleanup(true);
        }
        return finish();
    }

    if (pipe_state == ErrorPipeRead::ReadFailed) {
        result.stage = SpawnStage::ErrorPipe;
        result.spawn_errno = pipe_error;
        cleanup(true);
        return finish();
    }

    while (true) {
        const bool stop = cancelled && cancelled();
        if (stop || elapsed_ms(started) >= process.timeout_ms) {
            mark_stop(stop);
            cleanup();
            break;
        }
        int error = 0;
        const auto state = reap_once(pid, status, status_valid, error);
        if (state == ReapState::Reaped) break;
        if (state == ReapState::Failed) {
            retain_cleanup_uncertainty(result, error);
            break;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }

    decode_wait_status(result, status, status_valid);
    result.duration_ms = elapsed_ms(started);
    return result;
}

}  // namespace etroute
