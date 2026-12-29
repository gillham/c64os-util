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
            [sys.executable, "-m", "c64os_util.cli.car_main", *map(str, arguments)],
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
        text = result.stdout.decode().replace("\r\n", "\n")
        self.assertIn("  Updates: 1.0 to 1.01\n", text)
        self.assertIn("  note: marks 1 file(s) for scratching: gone\n", text)
        self.assertIn("  warning: contains an updater program", text)
        self.assertIn("Sequence:\n  warning: radio.car updates 1.0 to 1.01, but", text)

    def write_archive(self, name, root, archive_type, tree, version=3):
        def build(record_name, content):
            if isinstance(content, dict):
                record = ArchiveDirectory(name=record_name)
                for child_name, child in content.items():
                    record.append(build(child_name, child))
                return record
            if content is None:
                return ArchiveFile(name=record_name, file_type=CarRecordType.SCRATCH)
            record = ArchiveFile(name=record_name)
            record.write(content)
            return record

        archive = C64Archive(archive_type=archive_type, note=name)
        archive.header.version = version
        archive.root = build(root, tree)
        path = self.root / name
        with path.open("wb") as destination:
            archive.serialize(destination)
        return path

    def load(self, path):
        with open(path, "rb") as source:
            return C64Archive.deserialize(source)

    def test_append(self):
        self.create("--note", "FM radio")
        created = self.load(self.archive).header.timestamp.to_datetime()
        extra = self.root / "extra"
        (extra / "help").mkdir(parents=True)
        (extra / "help" / "topic").write_bytes(b"HELP")
        (self.root / "icon,prg").write_bytes(b"ICON")
        output = self.root / "more.car"
        result = self.run_car(
            "append", self.archive, self.root / "icon,prg", extra, "-o", output
        )
        self.assertEqual((result.returncode, result.stdout), (0, b""), result.stderr)
        archive = self.load(output)
        # the records of the archive come first, in whatever order they were read
        names = [record.name for record in archive.root]
        self.assertEqual(sorted(names[:2]), ["about.t", "main.o"])
        self.assertEqual(names[2:], ["icon", "extra"])
        self.assertEqual(archive.root["icon"].file_type, CarRecordType.PRGFILE)
        self.assertEqual(archive.root["extra"]["help"]["topic"].getvalue(), b"HELP")
        self.assertEqual(archive.header.note, "FM radio")
        self.assertEqual(archive.header.timestamp.to_datetime(), created)
        self.assertEqual(len(self.load(self.archive).root), 2)

        # in place, into a directory of the archive, merging with what is there
        (extra / "help" / "other,seq").write_bytes(b"MORE")
        options = ("--base", "fmradio/extra", "--sort", "--type", "install")
        options += ("--note", "changed", "--remove-files")
        result = self.run_car("append", "-i", output, extra / "help", *options)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"help already contains topic", result.stderr)
        self.assertEqual(self.load(output).header.note, "FM radio")
        (extra / "help" / "topic").write_bytes(b"NEW HELP")
        result = self.run_car("a", "-i", "-f", output, extra / "help", *options)
        self.assertEqual((result.returncode, result.stdout), (0, b""), result.stderr)
        archive = self.load(output)
        self.assertEqual(
            [record.name for record in archive.root],
            ["about.t", "extra", "icon", "main.o"],
        )
        help_dir = archive.root["extra"]["help"]
        self.assertEqual([record.name for record in help_dir], ["other", "topic"])
        self.assertEqual(help_dir["topic"].getvalue(), b"NEW HELP")
        self.assertEqual(archive.header.archive_type, CarArchiveType.INSTALL)
        self.assertEqual(archive.header.note, "changed")
        self.assertEqual(list((extra / "help").iterdir()), [])

    def test_append_output_and_errors(self):
        archive = self.write_archive(
            "two.car", "app", CarArchiveType.GENERAL, {"a": b"1"}, version=2
        )
        (self.root / "b").write_bytes(b"2")
        result = self.run_car("append", archive, self.root / "b", "--prg")
        self.assertEqual(result.returncode, 0, result.stderr)
        appended = C64Archive.deserialize(io.BytesIO(result.stdout))
        self.assertEqual(appended.header.version, 2)
        self.assertEqual(appended.root["b"].file_type, CarRecordType.PRGFILE)
        single = self.root / "single.car"
        self.assertEqual(
            self.run_car("create", self.root / "b", "-o", single).returncode, 0
        )
        previous = archive.read_bytes()
        for arguments, message in (
            ((archive, self.root / "missing"), b"not a regular file or directory"),
            ((archive, archive), b"cannot append the archive to itself"),
            ((archive, self.root / "b", "--base", "app/a"), b"only be appended to a"),
            ((archive, self.root / "b", "--base", "nope"), b"path not found"),
            ((archive, self.root / "b", "--exclude", "b"), b"no input records"),
            ((single, self.root / "b"), b"only be appended to a directory"),
        ):
            result = self.run_car("append", "-i", *arguments)
            self.assertEqual(result.returncode, 1, arguments)
            self.assertIn(message, result.stderr)
        self.assertEqual(archive.read_bytes(), previous)
        self.assertNotEqual(self.run_car("apppend", archive, "b").returncode, 0)

    def test_info(self):
        self.create("--note", "FM radio", "--type", "install")
        result = self.run_car("info", self.archive)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.decode().splitlines()
        self.assertEqual(lines[:2], ["type: install", "version: 3"])
        self.assertRegex(lines[2], r"^timestamp: \d{4}-\d\d-\d\d \d\d:\d\d$")
        self.assertEqual(lines[3], "note: FM radio")
        result = self.run_car("i", self.archive, "note")
        self.assertEqual(result.stdout.decode().splitlines(), ["FM radio"])
        for field, value in (
            ("note", "New note"),
            ("type", "restore"),
            ("timestamp", "2025-02-21 00:55"),
            ("version", "2"),
        ):
            result = self.run_car("info", self.archive, field, value)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b"")
            result = self.run_car("info", self.archive, field)
            self.assertEqual(result.stdout.decode().splitlines(), [value])
        archive = self.load(self.archive)
        self.assertEqual(archive.root["main.o"].getvalue(), b"\x00\x20\x60")
        self.assertEqual(self.run_car("info", self.archive, "note", "").returncode, 0)
        self.assertEqual(self.load(self.archive).header.note, "")
        self.assertEqual(
            self.run_car("info", self.archive, "timestamp", "now").returncode, 0
        )
        previous = self.archive.read_bytes()
        for field, value, message in (
            ("note", "x" * 32, b"note is longer"),
            ("type", "special", b"type must be one of"),
            ("timestamp", "yesterday", b"not a timestamp"),
            ("timestamp", "1899-12-31 23:59", b"cannot hold the year 1899"),
            ("version", "4", b"version must be 2 or 3"),
        ):
            result = self.run_car("info", self.archive, field, value)
            self.assertEqual(result.returncode, 1, value)
            self.assertIn(message, result.stderr)
        self.assertEqual(self.archive.read_bytes(), previous)

    def test_merge(self):
        components = "o/temporary/:updater\r".encode("petscii_c64en_lc")
        restore = self.write_archive(
            "restore.car",
            "os",
            CarArchiveType.RESTORE,
            {"settings": {"version.t": b"1.0\r"}, "z": b"1", "stale": b"2"},
            version=2,
        )
        first = self.write_archive(
            "first.car",
            "x 1.01  <- 1.0",
            CarArchiveType.INSTALL,
            {
                "settings": {"version.t": b"1.01\r", "components.t": components},
                "temporary": {"updater": b"first"},
                "stale": None,
            },
        )
        second = self.write_archive(
            "second.car",
            "x 1.02  <- 1.01",
            CarArchiveType.INSTALL,
            {"settings": {"version.t": b"1.02\r"}, "temporary": {"updater": b"second"}},
        )
        output = self.root / "merged.car"
        result = self.run_car("merge", restore, first, second, "-o", output, "--sort")
        self.assertEqual((result.returncode, result.stdout), (0, b""), result.stderr)
        self.assertIn(b"updater program in first.car is replaced", result.stderr)
        self.assertIn(b"C64 OS will run it the first time", result.stderr)
        archive = self.load(output)
        self.assertEqual(archive.header.archive_type, CarArchiveType.RESTORE)
        self.assertEqual(archive.header.note, "restore.car")
        self.assertEqual(
            [record.name for record in archive.root], ["settings", "temporary", "z"]
        )
        self.assertEqual(archive.root["settings"]["version.t"].getvalue(), b"1.02\r")
        self.assertEqual(archive.root["temporary"]["updater"].getvalue(), b"second")

        options = ("--chain-updaters", "--note", "All of it", "--type", "general")
        options += ("--root-name", "sys")
        result = self.run_car("m", restore, first, second, *options)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"chained the updater programs", result.stderr)
        archive = C64Archive.deserialize(io.BytesIO(result.stdout))
        self.assertEqual(archive.header.archive_type, CarArchiveType.GENERAL)
        self.assertEqual(archive.header.note, "All of it")
        self.assertEqual(archive.root.name, "sys")
        self.assertEqual(
            [record.name for record in archive.root["temporary"]],
            ["updater-1.01", "updater"],
        )

        result = self.run_car("merge", first, second, "-o", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = self.load(output)
        self.assertEqual(archive.header.archive_type, CarArchiveType.INSTALL)
        self.assertEqual(archive.root.name, "x 1.02  <- 1.0")
        self.assertEqual(archive.header.note, "second.car")
        self.assertEqual(archive.root[-1].record_type, CarRecordType.SCRATCH)

        previous = output.read_bytes()
        result = self.run_car("merge", restore, second, "-o", output)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"second.car updates 1.01 to 1.02", result.stderr)
        self.assertIn(b"--force", result.stderr)
        self.assertEqual(output.read_bytes(), previous)
        result = self.run_car("merge", restore, second, "-o", output, "--force")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"warning: second.car updates 1.01 to 1.02", result.stderr)

    def test_host_files_and_exclude_patterns(self):
        for name in (".DS_Store", "._main.o,prg", "Thumbs.db", ".memos", "b.bak"):
            (self.app / name).write_bytes(b"x")
        archive = self.create("--sort", "--exclude", "*.bak", "--exclude", "about*")
        self.assertEqual([r.name for r in archive.root], [".memos", "main.o"])
        archive = self.create("--sort", "--keep-host-files", "--exclude", "*.bak")
        self.assertEqual(
            [r.name for r in archive.root],
            [".DS_Store", "._main.o", ".memos", "Thumbs.db", "about.t", "main.o"],
        )

    def test_scratch_records(self):
        options = ("--scratch", "about.t", "--scratch", "docs/old/gone", "--sort")
        archive = self.create(*options, "--scratch", "about.t")
        self.assertEqual(
            [(r.name, r.record_type.name) for r in archive.root if r.name != "docs"],
            [("about.t", "SCRATCH"), ("about.t", "SEQFILE"), ("main.o", "PRGFILE")],
        )
        (gone,) = archive.root["docs"]["old"]
        self.assertEqual((gone.name, gone.record_type), ("gone", CarRecordType.SCRATCH))
        (self.root / "new").write_bytes(b"x")
        result = self.run_car(
            "append", "-i", self.archive, self.root / "new", "--scratch", "docs/other"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = self.load(self.archive)
        self.assertEqual([r.name for r in archive.root["docs"]], ["old", "other"])
        (self.app / "docs").mkdir()
        (self.app / "docs" / "note").write_bytes(b"x")
        for path, message in (
            ("docs", b"cannot scratch docs: it is a directory"),
            ("main.o/x", b"main.o is a file"),
            ("a//b", b"archive names must contain"),
        ):
            result = self.run_car("create", self.app, "--scratch", path)
            self.assertEqual(result.returncode, 1, path)
            self.assertIn(message, result.stderr)
        result = self.run_car("create", self.app / "main.o,prg", "--scratch", "x")
        self.assertIn(b"single file cannot scratch", result.stderr)

    def test_check_strict(self):
        self.create()
        result = self.run_car("check", "--strict", self.archive)
        self.assertEqual(result.returncode, 0, result.stderr)
        update = self.write_archive(
            "update.car",
            "x 1.01  <- 1.0",
            CarArchiveType.INSTALL,
            {"temporary": {"updater": b"\x00\x50\x60"}},
        )
        self.assertEqual(self.run_car("check", update).returncode, 0)
        result = self.run_car("check", "--strict", update)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"warning: contains an updater program", result.stdout)
        self.assertIn(b"1 warning(s), and --strict was given", result.stderr)

    def test_extract_boot_ultimate(self):
        components = "#r/library/:u64iec.r\r".encode("petscii_c64en_lc")
        restore = self.write_archive(
            "restore.car",
            "os",
            CarArchiveType.RESTORE,
            {
                "c64tools": {"c64os": b"start", "c64os setup": b"setup"},
                "settings": {"components.t": components},
            },
        )
        output = self.root / "stick"
        result = self.run_car(
            "extract", restore, "--ultimate", "--boot-ultimate", "-o", output
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            sorted(path.name for path in output.iterdir()),
            ["C64OS SETUP.seq", "C64OS.seq", "OS"],
        )
        self.assertEqual((output / "C64OS.seq").read_bytes(), b"start")
        self.assertEqual(
            (output / "OS" / "SETTINGS" / "COMPONENTS.T.seq").read_bytes(),
            components[1:],
        )
        self.assertTrue((output / "OS" / "C64TOOLS" / "C64OS.seq").is_file())
        # the option does not depend on how files are named
        plain = self.root / "plain"
        result = self.run_car("extract", restore, "--boot-ultimate", "-o", plain)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((plain / "c64os setup,seq").read_bytes(), b"setup")
        self.assertEqual(
            (plain / "os" / "settings" / "components.t,seq").read_bytes(),
            components[1:],
        )
        self.create()
        failed = self.root / "failed"
        result = self.run_car("extract", self.archive, "--boot-ultimate", "-o", failed)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"cannot make the system start up", result.stderr)
        self.assertFalse(failed.exists())

    def test_extract_chain_updaters(self):
        codec = "petscii_c64en_lc"
        components = "o/temporary/:updater\r#r/library/:u64iec.r\r".encode(codec)
        restore = self.write_archive(
            "restore.car",
            "os",
            CarArchiveType.RESTORE,
            {
                "c64tools": {"c64os": b"start", "c64os setup": b"setup"},
                "settings": {"version.t": b"1.0\r", "components.t": components},
            },
        )
        first = self.write_archive(
            "first.car",
            "x 1.01  <- 1.0",
            CarArchiveType.INSTALL,
            {"settings": {"version.t": b"1.01\r"}, "temporary": {"updater": b"one"}},
        )
        second = self.write_archive(
            "second.car",
            "x 1.02  <- 1.01",
            CarArchiveType.INSTALL,
            {"settings": {"version.t": b"1.02\r"}, "temporary": {"updater": b"two"}},
        )
        archives = (restore, first, second)
        plain = self.root / "plain"
        result = self.run_car("extract", *archives, "-o", plain)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"updater program in first.car is replaced", result.stderr)
        self.assertIn(b"--chain-updaters keeps them all", result.stderr)
        temporary = plain / "os" / "temporary"
        self.assertEqual([path.name for path in temporary.iterdir()], ["updater,seq"])
        self.assertEqual((temporary / "updater,seq").read_bytes(), b"two")
        self.assertEqual(
            (plain / "os" / "settings" / "components.t,seq").read_bytes(), components
        )

        chained = self.root / "chained"
        options = ("--chain-updaters", "--boot-ultimate", "--ultimate")
        result = self.run_car("extract", *archives, *options, "-o", chained)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"chained the updater programs", result.stderr)
        self.assertNotIn(b"is replaced", result.stderr)
        temporary = chained / "OS" / "TEMPORARY"
        self.assertEqual(
            sorted(path.name for path in temporary.iterdir()),
            ["UPDATER-1.01.seq", "UPDATER.seq"],
        )
        self.assertEqual((temporary / "UPDATER-1.01.seq").read_bytes(), b"one")
        self.assertEqual((temporary / "UPDATER.seq").read_bytes(), b"two")
        expected = "o/temporary/:updater-1.01\ro/temporary/:updater\r"
        expected += "r/library/:u64iec.r\r"
        self.assertEqual(
            (chained / "OS" / "SETTINGS" / "COMPONENTS.T.seq").read_bytes(),
            expected.encode(codec),
        )
        self.assertTrue((chained / "C64OS.seq").is_file())

        # without a component list that runs the updater, there is nothing to chain to
        failed = self.root / "failed"
        result = self.run_car(
            "extract", first, second, "--chain-updaters", "-o", failed
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"cannot chain updaters", result.stderr)
        self.assertFalse(failed.exists())
        # a single updater needs no chaining
        single = self.root / "single"
        result = self.run_car("extract", second, "--chain-updaters", "-o", single)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b"chained", result.stderr)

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
