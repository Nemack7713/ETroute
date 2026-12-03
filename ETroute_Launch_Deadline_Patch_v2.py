#!/usr/bin/env python3
# One change: enforce the native launch-handshake deadline, with host regressions.
# Run from the ETroute Codespace. No commits, pushes, or unrelated source changes.
import base64
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import zlib

PAYLOAD = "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"

def digest(data):
    return hashlib.sha256(data).hexdigest()

def run(args, cwd=None, env=None, timeout=60):
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True,
                            text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError("COMMAND_FAILED: " + args[0] + "\n" +
                           (result.stdout + result.stderr)[-3000:])
    return result.stdout.strip()

def atomic_write(path, data, mode):
    fd, name = tempfile.mkstemp(prefix=".etroute-deadline-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def main():
    os.environ["GIT_OPTIONAL_LOCKS"] = "0"
    root = Path(run(["git", "rev-parse", "--show-toplevel"]))
    remote = run(["git", "remote", "get-url", "origin"], cwd=root)
    if not re.search(r"github\.com[:/]Nemack7713/ETroute(?:\.git)?/?$", remote, re.I):
        raise RuntimeError("REPOSITORY_MISMATCH")
    package = json.loads(zlib.decompress(base64.b64decode(PAYLOAD)))
    changes = {k:base64.b64decode(v) for k,v in package["changes"].items()}
    snapshots = {}
    for name in sorted(set(package["guards"]) | set(changes)):
        path = root / name
        if path.resolve() != path.absolute() or path.is_symlink():
            raise RuntimeError("SYMLINK_REQUIRES_REVIEW: " + name)
        current = path.read_bytes() if path.exists() else None
        snapshots[name] = current
        if name in changes and current == changes[name]:
            continue
        expected = package["guards"].get(name)
        if expected is None:
            if current is not None:
                raise RuntimeError("EXISTING_FILE_REQUIRES_REVIEW: " + name)
        elif current is None or digest(current) != expected:
            raise RuntimeError("SOURCE_CHANGED_REQUIRES_REVIEW: " + name)
    pending = {k:v for k,v in changes.items() if snapshots[k] != v}
    if not pending:
        print("PATCH=ALREADY_APPLIED")
        print("SOURCE_WRITES=NONE")
        return
    compiler = shutil.which("g++")
    if not compiler:
        raise RuntimeError("GXX_MISSING; source unchanged")
    print("SOURCE_BASELINE=PASS", flush=True)
    with tempfile.TemporaryDirectory(prefix="etroute-deadline-check-") as folder:
        stage = Path(folder)
        for name, content in snapshots.items():
            content = changes.get(name, content)
            if content is not None:
                path = stage/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
        env = dict(os.environ, TMPDIR=folder)
        flags = [compiler, "-std=c++20", "-Wall", "-Wextra", "-Wpedantic",
                 "-Werror", "-pthread", "-I", str(stage/"native/include")]
        source = str(stage/"native/src/native_supervisor.cpp")
        tests = [
            ("deadline", [source, str(stage/"native/tests/launch_deadline_test.cpp"),
                          "-Wl,--wrap=chdir", "-Wl,--wrap=write"]),
            ("smoke", [source, str(stage/"native/tests/native_supervisor_smoke.cpp")]),
            ("abi", [str(stage/"native/tests/jni_abi_contract_test.cpp")])
        ]
        def build_test(test):
            label, inputs = test
            executable = stage/label
            run(flags + inputs + ["-o", str(executable)], env=env)

        # Compile concurrently, but finish every build before timing tests.
        try:
            available_cpus = len(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            available_cpus = os.cpu_count() or 1
        workers = max(1, min(2, available_cpus, len(tests)))
        print("BUILD_WORKERS=" + str(workers), flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(build_test, test) for test in tests]
            for future in concurrent.futures.as_completed(futures):
                future.result()
        # Keep deadline-sensitive regression runs free of our compiler jobs.
        for label, _ in tests:
            run([str(stage/label)], env=env, timeout=20)
            print(label.upper() + "_TEST=PASS", flush=True)
    # Refuse to overwrite edits made while the host tests were running.
    for name, expected in snapshots.items():
        path = root/name
        current = path.read_bytes() if path.exists() else None
        if path.is_symlink() or current != expected:
            raise RuntimeError("SOURCE_CHANGED_DURING_TEST: " + name)
    backup = Path(tempfile.mkdtemp(prefix="etroute-deadline-backup-"))
    modes = {}
    for name in pending:
        path = root/name
        modes[name] = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
        if snapshots[name] is not None:
            saved = backup/name
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_bytes(snapshots[name])
    applied = []
    try:
        for name, content in pending.items():
            atomic_write(root/name, content, modes[name])
            applied.append(name)
    except Exception:
        for name in reversed(applied):
            if snapshots[name] is None:
                (root/name).unlink()
            else:
                atomic_write(root/name, snapshots[name], modes[name])
        raise
    print("PATCH=APPLIED")
    print("SOURCE_FILES_UPDATED=" + str(len(pending)))
    print("BACKUP=" + str(backup))
    print("JNI_ABI=UNCHANGED")

try:
    main()
except Exception as error:
    print("PATCH=STOPPED: " + str(error))
finally:
    print("REMOTE_WRITES=NONE")
    print("TERMINAL_ALIVE=PASS")
