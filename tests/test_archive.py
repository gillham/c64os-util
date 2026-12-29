import datetime
import io
import os
import unittest
import unittest.mock
import zlib

from c64os_util.car import (
    ArchiveDirectory,
    ArchiveFile,
    C64Archive,
    CarArchiveType,
    CarCompressionType,
    CarRecordType,
)


class TestArchive(unittest.TestCase):
    def test_file(self):
        f = ArchiveFile(name="foo")
        f.write("hello world".encode("petscii_c64en_lc"))
        assert f.size == len("hello world")
        f.seek(0)
        data = f.read().decode("petscii_c64en_lc")
        assert data == "hello world"

    def test_directory(self):
        root = ArchiveDirectory(name="root")
        root += [
            ArchiveDirectory(name="foo"),
            ArchiveFile(name="bar"),
        ]
        assert len(root) == 2
        assert root["foo"] == root[0]
        assert root["bar"] == root[1]
        assert root["bar"] != root["foo"]
        with self.assertRaises(ValueError):
            root.append(ArchiveDirectory("bar"))

    def test_scratch_can_share_name(self):
        scratch = ArchiveFile(name="foo.t", file_type=CarRecordType.SCRATCH)
        new = ArchiveFile(name="foo.t")
        archive = self._create_archive()
        archive.root = ArchiveDirectory(name="root")
        archive.root.append(scratch)
        self.assertIs(archive.root["foo.t"], scratch)
        archive.root.append(new)
        self.assertIs(archive.root["foo.t"], new)
        for file_type in (CarRecordType.SCRATCH, CarRecordType.PRGFILE):
            with self.assertRaises(ValueError):
                archive.root.append(ArchiveFile(name="foo.t", file_type=file_type))
        with io.BytesIO() as buffer:
            archive.serialize(buffer)
            restored = C64Archive.deserialize(io.BytesIO(buffer.getvalue()))
        self.assertEqual(
            [record.file_type for record in restored.root],
            [CarRecordType.SCRATCH, CarRecordType.SEQFILE],
        )
        merged = ArchiveDirectory(name="root")
        merged.merge(archive.root)
        self.assertEqual(len(merged), 2)
        archive.rm("root/foo.t", sep="/")
        self.assertEqual(len(archive.root), 1)
        self.assertIs(archive.root[0], scratch)

    def test_merge(self):
        a = ArchiveDirectory(name="root")
        b = ArchiveDirectory(name="root")
        c = ArchiveDirectory(name="inner")
        d = ArchiveFile(name="foo.t")
        e = ArchiveFile(name="bar.t")
        f = ArchiveFile(name="baz.t")
        a += [d, f]
        c += [d, e]
        b += [c]
        with self.assertRaises(ValueError):
            b + c
        merged = a + b
        assert len(a) == 2
        assert len(b) == 1
        assert merged.name == "root"
        assert len(merged) == 3
        assert "inner" in merged
        assert "foo.t" in merged
        assert "baz.t" in merged
        assert len(merged["inner"]) == 2
        assert "foo.t" in merged["inner"]
        assert "bar.t" in merged["inner"]
        b += [d]
        with self.assertRaises(ValueError):
            a + b

    def test_ls(self):
        archive = self._create_archive()
        archive.root = ArchiveDirectory(name="root")
        archive["root"].append(ArchiveDirectory(name="inner"))
        archive["root"]["inner"].append(ArchiveFile(name="foo.t"))
        record = archive.ls("root", sep="/")
        assert isinstance(record, ArchiveDirectory)
        assert record == archive["root"]
        record = archive.ls("root/inner", sep="/")
        assert isinstance(record, ArchiveDirectory)
        assert record == archive["root"]["inner"]
        record = archive.ls("root/inner/foo.t", sep="/")
        assert isinstance(record, ArchiveFile)
        assert record == archive["root"]["inner"]["foo.t"]

    def test_mkdir(self):
        archive = self._create_archive()
        record = archive.mkdir("root", sep="/")
        assert "root" in archive
        assert isinstance(archive["root"], ArchiveDirectory)
        assert archive["root"].size == 0
        assert record == archive["root"]
        with self.assertRaises(ValueError):
            archive.mkdir("other", sep="/")
        record = archive.mkdir("root/inner", sep="/")
        assert archive["root"].size == 1
        assert "inner" in archive["root"]
        assert isinstance(archive["root"]["inner"], ArchiveDirectory)
        assert record == archive["root"]["inner"]
        with self.assertRaises(ValueError):
            archive.mkdir("root/inner", sep="/")
        archive.mkdir("root/inner", sep="/", exists_ok=True)
        assert archive["root"].size == 1
        with self.assertRaises(KeyError):
            archive.mkdir("root/deeper/nested", sep="/")
        record = archive.mkdir("root/deeper/nested", sep="/", create_missing=True)
        assert "deeper" in archive["root"]
        assert "nested" in archive["root"]["deeper"]
        assert isinstance(archive["root"]["deeper"]["nested"], ArchiveDirectory)
        assert record == archive["root"]["deeper"]["nested"]
        archive["root"].append(ArchiveFile(name="dummy"))
        with self.assertRaises(ValueError):
            archive.mkdir("root/dummy", sep="/")
        with self.assertRaises(ValueError):
            archive.mkdir("root/dummy", sep="/", exists_ok=True)

    def test_touch(self):
        archive = self._create_archive()
        record = archive.touch("foo.o", sep="/", file_type=CarRecordType.PRGFILE)
        assert "foo.o" in archive
        assert isinstance(archive["foo.o"], ArchiveFile)
        assert archive["foo.o"].file_type == CarRecordType.PRGFILE
        assert archive["foo.o"].compression_type == CarCompressionType.NONE
        assert not archive["foo.o"].size
        with self.assertRaises(ValueError):
            archive.touch("foo.o", sep="/")
        with self.assertRaises(ValueError):
            archive.touch("bar.t", sep="/")
        archive = self._create_archive()
        with self.assertRaises(ValueError):
            archive.touch("root/foo.t", sep="/")
        record = archive.touch("root/foo.t", sep="/", create_directories=True)
        assert "root" in archive
        assert isinstance(archive["root"], ArchiveDirectory)
        assert archive["root"].size == 1
        assert "foo.t" in archive["root"]
        assert isinstance(archive["root"]["foo.t"], ArchiveFile)
        assert archive["root"]["foo.t"].file_type == CarRecordType.SEQFILE
        with io.BytesIO() as f:
            f.write(5 * b"\0")
            f.seek(0)
            archive.touch("root/test.o", sep="/", buffer=f)
        assert "test.o" in archive["root"]
        assert isinstance(archive["root"]["test.o"], ArchiveFile)
        assert archive["root"]["test.o"].size == 5

    def test_rm(self):
        archive = self._create_archive()
        with self.assertRaises(ValueError):
            archive.rm("root", sep="/")
        archive.rm("root", sep="/", missing_ok=True)
        archive.root = ArchiveDirectory(name="root")
        archive["root"].append(ArchiveFile(name="foo.t"))
        assert archive["root"].size == 1
        assert "foo.t" in archive["root"]
        with self.assertRaises(ValueError):
            archive.rm("root", sep="/")
        archive.rm("root/foo.t", sep="/")
        assert archive["root"].size == 0
        assert "foo.t" not in archive["root"]
        archive.rm("root", sep="/")
        assert archive.root is None
        archive.root = ArchiveDirectory(name="root")
        archive["root"].append(ArchiveFile(name="foo.t"))
        archive.rm("root", sep="/", recursive=True)
        assert archive.root is None

    def test_record_header_matches_reference(self):
        record = ArchiveDirectory(name="test")
        record.append(ArchiveFile(name="untitled.t"))
        with open(os.path.join("tests", "data", "test.car"), "rb") as source:
            source.seek(48)
            expected = source.read(22)
        with io.BytesIO() as buffer:
            record.header.serialize(buffer)
            self.assertEqual(buffer.getvalue(), expected)

    def test_deserialize(self):
        path = os.path.join("tests", "data", "test.car")
        with open(path, "rb") as f:
            archive = C64Archive.deserialize(f)
        self.assertEqual(archive.header.version, 2)
        self._assert_archive(archive)

    def test_version_three_checksum(self):
        archive = self._create_archive()
        archive.root = ArchiveFile(name="example")
        archive.root.write(b"payload")
        with io.BytesIO() as buffer:
            archive.serialize(buffer)
            data = buffer.getvalue()
        self.assertEqual(data[11], 3)
        self.assertEqual(int.from_bytes(data[-4:], "little"), zlib.crc32(data[:-4]))
        restored = C64Archive.deserialize(io.BytesIO(data))
        self.assertEqual(restored.header.version, 3)
        self.assertEqual(restored.root.getvalue(), b"payload")
        damaged = bytearray(data)
        damaged[-5] ^= 1
        for invalid in (damaged, data[:-1], data[:-4]):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, "checksum"):
                    C64Archive.deserialize(io.BytesIO(invalid))

    def test_note_ends_at_first_nul(self):
        # Header copied from the C64 OS 1.09 update archive, which has stale bytes
        # after the note's terminator.
        data = b"\x02\xc364\xc1RCHIVE\x03\x7e\x07\x17\x02\x24"
        data += b"\xc364 \xcf\xd3 V1.09 \xd5PDATE\0NS/\xc9MAGE \xd6I"
        self.assertEqual(len(data), 48)
        data += b"S\0\0\0\0" + b"EXAMPLE".ljust(16, b"\xa0") + b"\0"
        data += zlib.crc32(data).to_bytes(4, "little")
        archive = C64Archive.deserialize(io.BytesIO(data))
        self.assertEqual(archive.header.note, "C64 OS v1.09 Update")
        self.assertEqual(archive.root.name, "example")

    def test_length_limits(self):
        archive = self._create_archive()
        archive.header.note = "n" * 31
        with self.assertRaisesRegex(ValueError, "note is longer than 31"):
            archive.header.note = "n" * 32
        with self.assertRaisesRegex(ValueError, "note is longer than 31"):
            C64Archive(note="n" * 32)
        record = ArchiveFile(name="n" * 16)
        with self.assertRaisesRegex(ValueError, "name is longer than 16"):
            record.name = "n" * 17
        with self.assertRaisesRegex(ValueError, "name is longer than 16"):
            ArchiveDirectory(name="n" * 17)

    def test_not_an_archive(self):
        with self.assertRaisesRegex(ValueError, "not a C64 Archive"):
            C64Archive.deserialize(io.BytesIO(b"# just some text\n" * 10))

    def test_version_two_round_trip(self):
        path = os.path.join("tests", "data", "test.car")
        with open(path, "rb") as source:
            archive = C64Archive.deserialize(source)
        with io.BytesIO() as buffer:
            archive.serialize(buffer)
            data = buffer.getvalue()
        self.assertEqual(data[11], 2)
        self.assertEqual(len(data), 94)
        self._assert_archive(C64Archive.deserialize(io.BytesIO(data)))

    def test_serialize(self):
        archive = self._create_archive()
        archive.root = ArchiveDirectory(name="test")
        archive.root.append(
            ArchiveFile(
                name="untitled.t",
                file_type=CarRecordType.SEQFILE,
                compression_type=CarCompressionType.NONE,
            )
        )
        with io.BytesIO() as f:
            archive.serialize(f)
            f.seek(0)
            archive = C64Archive.deserialize(f)
        assert archive.header.note == "hello world"
        self._assert_archive(archive)

    def _create_archive(self):
        timestamp = datetime.datetime(
            year=2022,
            month=5,
            day=13,
            hour=3,
            minute=27,
        )
        archive = C64Archive(
            archive_type=CarArchiveType.GENERAL, timestamp=timestamp, note="hello world"
        )
        return archive

    def _assert_archive(self, archive):
        assert archive.header.timestamp.year == 2022
        assert archive.header.timestamp.month == 5
        assert archive.header.timestamp.day == 13
        assert archive.header.timestamp.hour == 3
        assert archive.header.timestamp.minute == 27
        assert archive.header.archive_type == CarArchiveType.GENERAL
        assert isinstance(archive.root, ArchiveDirectory)
        assert archive.root.name == "test"
        assert isinstance(archive.root["untitled.t"], ArchiveFile)
        assert archive.root["untitled.t"].file_type == CarRecordType.SEQFILE
        assert archive.root["untitled.t"].compression_type == CarCompressionType.NONE


class TestRegressions(unittest.TestCase):
    def test_touch_creates_nested_directories(self):
        archive = C64Archive()
        archive.touch("a/b/c.t", sep="/", create_directories=True)
        assert archive.root.name == "a"
        assert isinstance(archive["a"]["b"]["c.t"], ArchiveFile)
        archive = C64Archive()
        archive.mkdir("a/b/c", sep="/", create_missing=True)
        assert isinstance(archive["a"]["b"]["c"], ArchiveDirectory)

    def test_iadd_rejects_duplicates(self):
        root = ArchiveDirectory(name="root")
        root += [ArchiveFile(name="foo")]
        with self.assertRaises(ValueError):
            root += [ArchiveFile(name="foo")]
        with self.assertRaises(ValueError):
            root.extend([ArchiveFile(name="bar"), ArchiveFile(name="bar")])
        assert isinstance(root, ArchiveDirectory)
        assert root.keys() == ["foo", "bar"]
        root += [ArchiveFile(name="foo", file_type=CarRecordType.SCRATCH)]
        assert len(root) == 3

    def test_rm_missing_ok(self):
        archive = C64Archive()
        archive.mkdir("root", sep="/")
        archive.rm("root/nope", sep="/", missing_ok=True)
        archive.rm("root/nope/deeper", sep="/", missing_ok=True)
        archive.rm("other/nope", sep="/", missing_ok=True)
        with self.assertRaises(ValueError):
            archive.rm("root/nope", sep="/")
        assert archive["root"].size == 0

    def test_default_timestamp_is_not_frozen(self):
        with unittest.mock.patch("c64os_util.car.header.datetime") as mock:
            mock.datetime.now.return_value = datetime.datetime(2001, 2, 3, 4, 5)
            mock.timezone = datetime.timezone
            timestamp = C64Archive().header.timestamp
        assert (timestamp.year, timestamp.month, timestamp.day) == (2001, 2, 3)

    def test_damaged_archives(self):
        archive = C64Archive(note="damaged")
        archive.header.version = 2
        archive.root = ArchiveDirectory(name="dir")
        archive.root.append(ArchiveFile(name="file"))
        archive.root["file"].write(b"0123456789")
        with io.BytesIO() as buffer:
            archive.serialize(buffer)
            data = bytearray(buffer.getvalue())
        C64Archive.deserialize(io.BytesIO(data))
        # padding after the records of a version 2 archive is ignored
        C64Archive.deserialize(io.BytesIO(data + b"\r" * 20))
        with self.assertRaisesRegex(ValueError, "'file' should hold 10 bytes.*only 7"):
            C64Archive.deserialize(io.BytesIO(data[:-3]))
        with self.assertRaisesRegex(ValueError, "record header is incomplete"):
            C64Archive.deserialize(io.BytesIO(data[:80]))
        with self.assertRaisesRegex(ValueError, "truncated"):
            C64Archive.deserialize(io.BytesIO(data[:48]))
        file_header = 48 + 22
        for offset, value, message in (
            (0, 9, "unknown CAR archive type: 9"),
            (file_header, 0x58, "cannot read the record 'file': unknown.*0x58"),
            (file_header + 21, 1, "'file': unsupported compression type 1 .RLE"),
            (file_header + 21, 7, "'file': unsupported compression type 7 .unknown"),
        ):
            damaged = bytearray(data)
            damaged[offset] = value
            with self.assertRaisesRegex(ValueError, message):
                C64Archive.deserialize(io.BytesIO(damaged))

    def test_lock_byte(self):
        archive = C64Archive()
        archive.root = ArchiveDirectory(name="dir")
        archive.root.append(ArchiveFile(name="file"))
        self.assertEqual(archive.root["file"].lock, 0)
        archive.root["file"].lock = 1
        archive.root.lock = 0x80
        with self.assertRaises(ValueError):
            archive.root.lock = 256
        with io.BytesIO() as buffer:
            archive.serialize(buffer)
            data = buffer.getvalue()
        self.assertEqual((data[49], data[71]), (0x80, 1))
        archive = C64Archive.deserialize(io.BytesIO(data))
        self.assertEqual((archive.root.lock, archive.root["file"].lock), (0x80, 1))

    def test_iterating_a_single_file(self):
        archive = C64Archive()
        archive.root = ArchiveFile(name="file")
        self.assertEqual(list(archive), [(["file"], archive.root)])

    def test_error_messages(self):
        archive = C64Archive()
        archive.mkdir("a/b", sep="/", create_missing=True)
        archive.touch("a/b/file", sep="/")
        for call, message in (
            (lambda: archive.ls("x", sep="/"), "no record named x"),
            (lambda: archive.ls("a/b/file/x", sep="/"), "file is not a directory"),
            (lambda: archive.rm("a/b", sep="/"), "directory is not empty: a/b"),
            (lambda: archive.rm("a/x", sep="/"), "no record at a/x"),
            (lambda: archive.rm("a", sep="/"), "directory is not empty: a"),
            (lambda: archive.rm("x", sep="/"), "no record named x"),
            (lambda: archive.mkdir("a/b", sep="/"), "directory already exists at a/b"),
            (lambda: archive.mkdir("a/b/file", sep="/"), "file already exists"),
            (lambda: archive.touch("a/b/file", sep="/"), "already exists at a/b/file"),
        ):
            with self.assertRaisesRegex(ValueError, message):
                call()
