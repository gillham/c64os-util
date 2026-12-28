import io
import os
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from c64os_util.car import ArchiveFile, C64Archive, CarArchiveType, CarRecordType


class TestCarCLI(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.app = self.root / "fmradio"
        self.app.mkdir()
        (self.app / "main.o,prg").write_bytes(b"\x00\x20\x60")
        (self.app / "about.t,seq").write_bytes(b"ABOUT\r")
        self.archive = self.root / "radio.car"

    def run_car(self, *arguments):
        environment = os.environ.copy()
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        result = subprocess.run(
            [sys.executable, "-m", "scripts.car", *map(str, arguments)],
            cwd=Path(__file__).resolve().parents[1],
            env=environment,
            capture_output=True,
            check=False,
        )
        return result

    def create(self, *options):
        result = self.run_car("create", self.app, "-o", self.archive, *options)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"")
        with self.archive.open("rb") as source:
            return C64Archive.deserialize(source)

    def test_create_types_names_and_contents(self):
        archive = self.create("--type", "general", "--note", "FM radio", "--sort")
        self.assertEqual(archive.header.archive_type, CarArchiveType.GENERAL)
        self.assertEqual(archive.header.note, "FM radio")
        self.assertEqual(archive.root.name, "fmradio")
        self.assertEqual(
            [record.name for record in archive.root], ["about.t", "main.o"]
        )
        self.assertEqual(archive.root["main.o"].file_type, CarRecordType.PRGFILE)
        self.assertEqual(archive.root["main.o"].getvalue(), b"\x00\x20\x60")
        self.assertEqual(archive.root["about.t"].file_type, CarRecordType.SEQFILE)
        self.assertEqual(archive.root["about.t"].getvalue(), b"ABOUT\r")

    def test_root_name(self):
        archive = self.create("--root-name", "FM Radio 5807")
        self.assertEqual(archive.root.name, "FM Radio 5807")
        self.assertEqual(archive.root["main.o"].getvalue(), b"\x00\x20\x60")
        self.assertTrue(self.app.is_dir())
        self.assertTrue((self.app / "main.o,prg").is_file())
        previous = self.archive.read_bytes()
        for name in ("", "this-name-is-too-long"):
            result = self.run_car(
                "create", self.app, "--root-name", name, "-o", self.archive
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(self.archive.read_bytes(), previous)

    def test_binary_stdout_single_file_and_default_type(self):
        source = self.root / "data"
        source.write_bytes(b"\x00\xff\r")
        result = self.run_car("c", source)
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = C64Archive.deserialize(io.BytesIO(result.stdout))
        self.assertEqual(archive.root.name, "data")
        self.assertEqual(archive.root.file_type, CarRecordType.SEQFILE)
        self.assertEqual(archive.root.getvalue(), source.read_bytes())
        result = self.run_car("create", source, "--prg")
        archive = C64Archive.deserialize(io.BytesIO(result.stdout))
        self.assertEqual(archive.root.file_type, CarRecordType.PRGFILE)

    def test_filtering_and_recursion(self):
        nested = self.app / "nested"
        nested.mkdir()
        (nested / "data").write_bytes(b"nested")
        (self.app / "empty").mkdir()
        archive = self.create("--no-recursive", "--exclude", "*.t,seq")
        self.assertEqual([record.name for record in archive.root], ["main.o"])
        archive = self.create("--recursive", "--no-empty-dir", "--sort")
        self.assertNotIn("empty", archive.root)
        self.assertEqual(archive.root["nested"]["data"].getvalue(), b"nested")

    def test_multiple_inputs(self):
        result = self.run_car(
            "create", self.app / "main.o,prg", self.app / "about.t,seq", "--sort"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = C64Archive.deserialize(io.BytesIO(result.stdout))
        self.assertEqual(archive.root.name, "archive")
        self.assertEqual(
            [record.name for record in archive.root], ["about.t", "main.o"]
        )

    def test_list_root_base_and_depth(self):
        nested = self.app / "nested"
        nested.mkdir()
        (nested / "data").write_bytes(b"nested")
        self.create("--sort")
        result = self.run_car("list", self.archive)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = result.stdout.decode()
        self.assertIn("Type: general", text)
        self.assertIn("PRG", text)
        self.assertIn("SEQ", text)
        self.assertIn("fmradio/nested/data", text)
        result = self.run_car("l", self.archive, "fmradio/nested", "--depth", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"fmradio/nested", result.stdout)
        self.assertNotIn(b"fmradio/nested/data", result.stdout)
        result = self.run_car("list", self.archive, "--depth", "1")
        self.assertNotIn(b"fmradio/nested/data", result.stdout)

    def test_list_version_two_header(self):
        path = Path(__file__).resolve().parent / "data" / "test.car"
        result = self.run_car("list", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.decode().splitlines()[:3],
            ["Type: general", "Version: 2", "Created: 2022-05-13 03:27"],
        )

    def test_list_scratch_records(self):
        # Assembled by hand (not by the library), using a record header copied from
        # the C64 OS 1.08 update archive.
        data = b"\x02\xc364\xc1RCHIVE\x03\x7d\x08\x03\x04\x04" + bytes(31)
        data += b"D\0\x01\0\0" + b"C64TOOLS".ljust(16, b"\xa0") + b"\0"
        data += b"-\0\0\0\0" + b"EXLABELU".ljust(16, b"\xa0") + b"\0"
        data += zlib.crc32(data).to_bytes(4, "little")
        self.archive.write_bytes(data)
        archive = C64Archive.deserialize(io.BytesIO(data))
        self.assertEqual(archive.root["exlabelu"].file_type, CarRecordType.SCRATCH)
        with io.BytesIO() as buffer:
            archive.serialize(buffer)
            self.assertEqual(buffer.getvalue(), data)
        result = self.run_car("list", self.archive)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SCR        0 c64tools/exlabelu", result.stdout.decode())

    def test_list_with_limited_output_encoding(self):
        archive = C64Archive()
        archive.root = ArchiveFile(name=b"IO\xe4I2C.S".decode("petscii_c64en_lc"))
        with self.archive.open("wb") as destination:
            archive.serialize(destination)
        with mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}):
            result = self.run_car("list", self.archive)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"io?i2c.s", result.stdout)

    def test_failure_preserves_existing_output_and_sources(self):
        self.archive.write_bytes(b"previous output")
        (self.app / "this-name-is-too-long").write_bytes(b"data")
        result = self.run_car("create", self.app, "-o", self.archive, "--remove-files")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b"Traceback", result.stderr)
        self.assertEqual(self.archive.read_bytes(), b"previous output")
        self.assertTrue((self.app / "main.o,prg").exists())

    def test_sixteen_character_filename(self):
        source = self.app / "abcdefghijklmnop,prg"
        source.write_bytes(b"\x00\x20\x60")
        archive = self.create()
        self.assertIn("abcdefghijklmnop", archive.root)
        self.assertEqual(
            archive.root["abcdefghijklmnop"].getvalue(), source.read_bytes()
        )

    def test_underscore_filename(self):
        (self.app / "i2c.lib.cas_fe.r,prg").write_bytes(b"\x00\x20\x60")
        archive = self.create()
        self.assertIn("i2c.lib.cas_fe.r", archive.root)
        self.assertIn(b"I2C.LIB.CAS\xa4FE.R", self.archive.read_bytes())
        result = self.run_car("list", self.archive)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"fmradio/i2c.lib.cas_fe.r", result.stdout)

    def test_remove_files_and_output_inside_input(self):
        self.archive = self.app / "radio.car"
        self.archive.write_bytes(b"old output")
        archive = self.create("--remove-files")
        self.assertNotIn("radio.car", archive.root)
        self.assertFalse((self.app / "main.o,prg").exists())
        self.assertTrue(self.archive.exists())

    def test_duplicate_names_and_symlinks_are_rejected(self):
        duplicate = self.app / "main.o,seq"
        duplicate.write_bytes(b"different type, same name")
        result = self.run_car("create", self.app, "-o", self.archive)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.archive.exists())
        duplicate.unlink()
        (self.app / "loop").symlink_to(self.app, target_is_directory=True)
        result = self.run_car("create", self.app, "-o", self.archive)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"symbolic links", result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_excluded_files_survive_removal(self):
        archive = self.create("--remove-files", "--exclude", "*.t,seq")
        self.assertEqual([record.name for record in archive.root], ["main.o"])
        self.assertTrue((self.app / "about.t,seq").exists())
        self.assertFalse((self.app / "main.o,prg").exists())

    def test_output_failure_preserves_sources(self):
        result = self.run_car(
            "create",
            self.app,
            "-o",
            self.root / "missing" / "radio.car",
            "--remove-files",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.app / "main.o,prg").exists())
        self.assertNotIn(b"Traceback", result.stderr)

    def test_error_messages(self):
        self.create()
        text = self.root / "text"
        text.write_bytes(b"# just some text\n" * 10)
        cases = (
            (("create", self.app, "--note", "n" * 32), b"note is longer than 31"),
            (("list", self.archive, "nope"), b"path not found in archive: nope"),
            (("list", self.archive, "fmradio/nope"), b"archive: fmradio/nope"),
            (("list", text), b"not a C64 Archive"),
        )
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                result = self.run_car(*arguments)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, b"")
                self.assertIn(message, result.stderr)

    def test_errors(self):
        cases = (
            (),
            ("create", self.root / "missing"),
            ("create", self.app, "--exclude", "*"),
            ("create", self.app / "main.o,prg", "-o", self.app / "main.o,prg"),
            ("list", self.root / "missing.car"),
        )
        for arguments in cases:
            with self.subTest(arguments=arguments):
                result = self.run_car(*arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(b"Traceback", result.stderr)
        self.create()
        for options in (("not-found",), ("--depth", "-2")):
            result = self.run_car("list", self.archive, *options)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b"Traceback", result.stderr)
