import io
import os
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from c64os_util.car import (
    ArchiveDirectory,
    ArchiveFile,
    C64Archive,
    CarArchiveType,
    CarRecordType,
)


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

    def test_extract_round_trip(self):
        nested = self.app / "nested"
        nested.mkdir()
        (nested / "read_me").write_bytes(b"nested")
        original = self.create("--sort")
        out = self.root / "out"
        result = self.run_car("extract", self.archive, "-o", out, "--verbose")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertIn(b"write fmradio/main.o,prg", result.stdout)
        self.assertEqual((out / "fmradio" / "main.o,prg").read_bytes(), b"\x00\x20\x60")
        self.app = out / "fmradio"
        self.archive = self.root / "again.car"
        again = self.create("--sort")
        self.assertEqual(
            [(r.name, r.record_type) for r in again.root],
            [(r.name, r.record_type) for r in original.root],
        )
        self.assertEqual(again.root["nested"]["read_me"].getvalue(), b"nested")
        result = self.run_car("e", self.root / "radio.car", "-o", out)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"already exists (use --force", result.stderr)
        for option in ("--force", "--skip"):
            result = self.run_car("extract", self.root / "radio.car", "-o", out, option)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_round_trip_in_every_naming_style(self):
        archive = C64Archive()
        archive.root = ArchiveDirectory(name="Desktop Designer")
        help_dir = ArchiveDirectory(name="Help")
        help_dir.append(ArchiveFile(name=".hidden"))
        help_dir.append(ArchiveFile(name="hello.prg"))
        records = [
            ArchiveFile(name="RS.lib.r", file_type=CarRecordType.PRGFILE),
            ArchiveFile(name="rS.lib.r", file_type=CarRecordType.PRGFILE),
            ArchiveFile(name="i2c.lib.cas_fe.r"),
            help_dir,
            ArchiveDirectory(name="empty"),
        ]
        for index, record in enumerate(records):
            if isinstance(record, ArchiveFile):
                record.write(b"C64File\0 is not special here %d" % index)
            archive.root.append(record)
        with self.archive.open("wb") as destination:
            archive.serialize(destination)

        def tree(record):
            if isinstance(record, ArchiveDirectory):
                return (record.name, [tree(child) for child in record])
            return (record.name, record.file_type, record.getvalue())

        for style in ("--wrap", "--ultimate"):
            with self.subTest(style=style):
                out = self.root / style
                result = self.run_car("extract", self.archive, "-o", out, style)
                self.assertEqual((result.returncode, result.stderr), (0, b""))
                rebuilt = self.root / f"{style}.car"
                (source,) = out.iterdir()
                result = self.run_car("create", source, "-o", rebuilt, style)
                self.assertEqual(result.returncode, 0, result.stderr)
                with rebuilt.open("rb") as stream:
                    again = C64Archive.deserialize(stream)

                def by_name(record):
                    name, *rest = tree(record)
                    if isinstance(record, ArchiveDirectory):
                        rest = [sorted(by_name(child) for child in record)]
                    return (name, *map(repr, rest))

                self.assertEqual(by_name(again.root), by_name(archive.root))
        result = self.run_car("create", self.root, "--wrap", "--ultimate")
        self.assertEqual(result.returncode, 2)

    def test_extract_warnings(self):
        archive = C64Archive(archive_type=CarArchiveType.INSTALL)
        archive.root = ArchiveDirectory(name="b 1.01  <- 1.0")
        archive.root.append(ArchiveDirectory(name="temporary"))
        archive.root["temporary"].append(ArchiveFile(name="updater"))
        archive.root.append(ArchiveFile(name="RS.r"))
        archive.root.append(ArchiveFile(name="rS.r"))
        archive.root.append(ArchiveFile(name="gone", file_type=CarRecordType.SCRATCH))
        with self.archive.open("wb") as destination:
            archive.serialize(destination)
        out = self.root / "out"
        result = self.run_car("extract", self.archive, "-o", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        warnings = result.stderr.decode().splitlines()
        self.assertEqual(len(warnings), 3)
        self.assertIn("radio.car contains an updater program", warnings[0])
        self.assertIn("differ only by case", warnings[1])
        self.assertIn("marked for scratching", warnings[2])
        self.assertTrue((out / "os" / "temporary" / "updater,seq").is_file())
        out = self.root / "wrapped"
        result = self.run_car(
            "extract", self.archive, "-o", out, "--wrap", "--scratch", "--system", "sys"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stderr.decode().splitlines()), 1)
        self.assertEqual(
            sorted(path.name for path in (out / "sys").iterdir()),
            ["RS.r.S00", "rS.r.S01", "temporary"],
        )
        result = self.run_car("check", self.archive, self.archive)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = result.stdout.decode()
        self.assertIn("  Updates: 1.0 to 1.01\n", text)
        self.assertIn("  note: marks 1 file(s) for scratching: gone\n", text)
        self.assertIn("  warning: contains an updater program", text)
        self.assertIn("Sequence:\n  warning: radio.car updates 1.0 to 1.01, but", text)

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
