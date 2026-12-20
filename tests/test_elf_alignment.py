"""Regression fixtures for the ELF gate; no fixture binaries are executed."""
import contextlib
import importlib.util
import io
from pathlib import Path
import struct
import tempfile
import unittest
import warnings
import zipfile

spec = importlib.util.spec_from_file_location(
    "elf_gate", Path(__file__).resolve().parents[1] / "tools/verify_elf_alignment.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def elf(machine=183, alignment=16384, offset=0, vaddr=0, count=1, size=120):
    header = b"\x7fELF\x02\x01\x01" + bytes(9)
    header += struct.pack("<HHIQQQIHHHHHH", 3, machine, 1, 0, 64, 0,
                          0, 64, 56, count, 0, 0, 0)
    return header + struct.pack("<IIQQQQQQ", 1, 5, offset, vaddr, 0,
                                size, size, alignment)


class GateTests(unittest.TestCase):
    def archive(self, entries, profile="aar", duplicate=False):
        folder = Path(tempfile.mkdtemp(prefix="etroute-elf-fixture-"))
        path = folder / ("fixture.aar" if profile == "aar" else "fixture.apk")
        with zipfile.ZipFile(path, "x") as archive:
            for name, data, method in entries:
                archive.writestr(name, data, compress_type=method)
            if duplicate:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    archive.writestr(entries[0][0], entries[0][1])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = gate.check_archive(path, profile)
        return result, out.getvalue()

    def aar(self, arm=16384, x86=16384):
        return [(f"jni/arm64-v8a/{gate.LIB}", elf(alignment=arm), 0),
                (f"jni/x86_64/{gate.LIB}", elf(62, x86), 0)]

    def runtime(self, method=zipfile.ZIP_DEFLATED):
        return [(f"lib/arm64-v8a/{name}", elf(), method)
                for name in sorted(gate.RUNTIME_LIBS)]

    def test_two_abis_pass(self):
        self.assertEqual(0, self.archive(self.aar())[0])

    def test_old_4k_arm_and_x86_fail(self):
        result, output = self.archive(self.aar(4096, 4096))
        self.assertEqual(1, result)
        self.assertEqual(2, output.count("PT_LOAD alignment=0x1000"))

    def test_missing_abi_fails(self):
        self.assertEqual(1, self.archive(self.aar()[:1])[0])

    def test_duplicate_entry_fails(self):
        self.assertEqual(1, self.archive(self.aar(), duplicate=True)[0])

    def test_wrong_machine_fails(self):
        with self.assertRaises(ValueError):
            gate.check_elf(elf(62), 183)

    def test_non_power_of_two_fails(self):
        with self.assertRaises(ValueError):
            gate.check_elf(elf(alignment=24576), 183)

    def test_incongruent_segment_fails(self):
        with self.assertRaises(ValueError):
            gate.check_elf(elf(vaddr=4096), 183)

    def test_truncated_header_fails(self):
        with self.assertRaises(ValueError):
            gate.check_elf(elf()[:80], 183)

    def test_zero_loads_fails(self):
        with self.assertRaises(ValueError):
            gate.check_elf(elf(count=0), 183)

    def test_invalid_file_bounds_fail(self):
        with self.assertRaises(ValueError):
            gate.check_elf(elf(size=121), 183)

    def test_invalid_payload_extension_fails(self):
        entries = self.runtime() + [("assets/runtimepack/payload/lib/python3.14/lib-dynload/_ssl.so",
                                    elf(alignment=4096), 8)]
        self.assertEqual(1, self.archive(entries, "runtimepack")[0])

    def test_payload_elf_without_so_suffix_checked(self):
        entries = self.runtime() + [("assets/runtimepack/payload/native",
                                    elf(alignment=4096), 8)]
        self.assertEqual(1, self.archive(entries, "runtimepack")[0])

    def test_runtimepack_compressed_pass(self):
        result, output = self.archive(self.runtime(), "runtimepack")
        self.assertEqual(0, result)
        self.assertIn("COMPRESSED_APK_NATIVE=6", output)

    def test_runtimepack_missing_worker_fails(self):
        entries = [e for e in self.runtime() if "worker" not in e[0]]
        self.assertEqual(1, self.archive(entries, "runtimepack")[0])

    def test_stored_unaligned_apk_fails(self):
        self.assertEqual(1, self.archive(self.runtime(0), "runtimepack")[0])

    def test_stored_aligned_apk_passes(self):
        folder = Path(tempfile.mkdtemp(prefix="etroute-elf-fixture-"))
        p = folder / "aligned.apk"
        with zipfile.ZipFile(p, "x") as z:
            for name, data, method in self.runtime(0):
                info = zipfile.ZipInfo(name)
                padding = (-(z.fp.tell() + 30 + len(name.encode()) + 4)) % gate.PAGE
                info.extra = struct.pack("<HH", 0xCAFE, padding) + bytes(padding)
                z.writestr(info, data, compress_type=method)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, gate.check_archive(p, "runtimepack"))

    def test_empty_instrumentation_is_explicitly_allowed(self):
        self.assertEqual(0, self.archive([("classes.dex", b"dex", 8)], "instrumentation")[0])

    def test_non_elf_native_rejected(self):
        e = self.aar()
        e[0] = (e[0][0], b"not ELF", 0)
        self.assertEqual(1, self.archive(e)[0])

    def test_unknown_abi_fails(self):
        self.assertEqual(1, self.archive(self.aar() + [("jni/riscv64/other.so", elf(), 0)])[0])

    def test_elf_outside_expected_locations_fails(self):
        self.assertEqual(1, self.archive(self.aar() + [("other.bin", elf(), 0)])[0])


if __name__ == "__main__":
    unittest.main()
