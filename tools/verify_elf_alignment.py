#!/usr/bin/env python3
"""Fail-closed, read-only ELF and APK packaging alignment gate."""
import argparse
import collections
import struct
import sys
import zipfile
from pathlib import Path

PAGE = 16384
MACHINES = {"arm64-v8a": 183, "x86_64": 62}
LIB = "libetroute_native_supervisor.so"
RUNTIME_LIBS = {LIB, "libetroute_python_worker.so", "libpython3.14.so",
                "libcrypto_python.so", "libssl_python.so", "libsqlite3_python.so"}
MAX_MEMBER = 256 * 1024 * 1024
MAX_TOTAL = 1024 * 1024 * 1024


def check_elf(data, machine):
    if len(data) < 64 or data[:7] != b"\x7fELF\x02\x01\x01":
        raise ValueError("not ELF64 little-endian")
    fields = struct.unpack_from("<HHIQQQIHHHHHH", data, 16)
    typ, actual, version, _, offset, _, _, ehsize, stride, count, *_ = fields
    if typ != 3 or actual != machine or version != 1 or ehsize != 64:
        raise ValueError(f"unexpected ELF type/machine/header: {typ}/{actual}")
    if stride != 56 or not 0 < count <= 1024 or offset < 64 or offset + stride * count > len(data):
        raise ValueError("invalid program header table")
    alignments = []
    for i in range(count):
        kind, _, pos, addr, _, filesz, memsz, align = struct.unpack_from(
            "<IIQQQQQQ", data, offset + i * stride)
        if kind != 1:
            continue
        if filesz > memsz or pos + filesz > len(data):
            raise ValueError("invalid PT_LOAD bounds")
        if align < PAGE or align & (align - 1) or (pos - addr) % align:
            raise ValueError(f"PT_LOAD alignment={align:#x}, offset={pos:#x}, vaddr={addr:#x}")
        alignments.append(align)
    if not alignments:
        raise ValueError("no PT_LOAD segments")
    return min(alignments)


def check_archive(path, profile):
    prefix = "jni/" if profile == "aar" else "lib/"
    abis = ("arm64-v8a",) if profile == "runtimepack" else tuple(MACHINES)
    required = {f"{prefix}{abi}/{name}" for abi in abis
                for name in (RUNTIME_LIBS if profile == "runtimepack" else {LIB})}
    if profile == "instrumentation":
        required = set()
    errors, checked, compressed = [], 0, 0
    with zipfile.ZipFile(path) as archive, path.open("rb") as raw:
        entries = archive.infolist()
        names = collections.Counter(i.filename for i in entries)
        errors.extend(f"duplicate ZIP entry: {n}" for n, count in names.items() if count > 1)
        errors.extend(f"missing native entry: {n}" for n in sorted(required - names.keys()))
        if len(entries) > 50000 or sum(i.file_size for i in entries) > MAX_TOTAL:
            raise ValueError("archive exceeds inspection bounds")
        for info in entries:
            if info.is_dir():
                continue
            name = info.filename
            native_path = name.startswith(prefix)
            try:
                with archive.open(info) as stream:
                    magic = stream.read(4)
                if not (native_path or name.endswith(".so") or magic == b"\x7fELF"):
                    continue
                if info.file_size > MAX_MEMBER:
                    raise ValueError("native member exceeds inspection bounds")
                if native_path:
                    parts = name.split("/")
                    if len(parts) != 3 or parts[1] not in abis or not name.endswith(".so"):
                        raise ValueError("unexpected native ABI/path")
                    machine = MACHINES[parts[1]]
                elif profile == "runtimepack" and name.startswith("assets/runtimepack/payload/"):
                    machine = MACHINES["arm64-v8a"]
                else:
                    raise ValueError("ELF outside expected native/payload paths")
                alignment = check_elf(archive.read(info), machine)
                if profile != "aar" and native_path:
                    if info.compress_type == zipfile.ZIP_STORED:
                        raw.seek(info.header_offset)
                        header = raw.read(30)
                        if len(header) != 30 or header[:4] != b"PK\x03\x04":
                            raise ValueError("invalid local ZIP header")
                        name_len, extra_len = struct.unpack_from("<HH", header, 26)
                        if (info.header_offset + 30 + name_len + extra_len) % PAGE:
                            raise ValueError("stored APK native entry is not 16 KB ZIP-aligned")
                    elif info.compress_type == zipfile.ZIP_DEFLATED:
                        compressed += 1  # extraction packaging, not direct mapping
                    else:
                        raise ValueError("unexpected APK compression method")
                checked += 1
                print(f"PASS {name} minimum_PT_LOAD={alignment:#x}")
            except (ValueError, OSError, RuntimeError, zipfile.BadZipFile, struct.error) as exc:
                errors.append(f"{name}: {exc}")
    if not checked and profile != "instrumentation":
        errors.append("no qualifying ELF files")
    for error in errors:
        print(f"FAIL {error}")
    print(f"ELF_ALIGNMENT_GATE={'FAIL' if errors else 'PASS'} "
          f"PROFILE={profile} ALIGNED={checked} ERRORS={len(errors)} "
          f"COMPRESSED_APK_NATIVE={compressed}")
    return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True,
                        choices=("aar", "device", "runtimepack", "instrumentation"))
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        return check_archive(args.archive, args.profile)
    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile, struct.error) as exc:
        print(f"ELF_ALIGNMENT_GATE=FAIL {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
