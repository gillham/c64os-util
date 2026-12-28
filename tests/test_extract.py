import os
import tempfile
import unittest
from pathlib import Path

from c64os_util.car import (
    ArchiveDirectory,
    ArchiveFile,
    C64Archive,
    CarArchiveType,
    CarRecordType,
)
from c64os_util.car.extract import (
    Existing,
    Extractor,
    NameStyle,
    case_collisions,
    parse_ultimate_file_name,
    parse_ultimate_name,
    parse_x00,
    ultimate_name,
)


def make_file(name, data=b"", file_type=CarRecordType.SEQFILE):
    record = ArchiveFile(name=name, file_type=file_type)
    record.write(data)
    return record


def make_archive(*children, root="app", archive_type=CarArchiveType.GENERAL):
    archive = C64Archive(archive_type=archive_type)
    archive.root = ArchiveDirectory(name=root)
    for child in children:
        archive.root.append(child)
    return archive


class TestExtract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.out = Path(temporary.name) / "out"

    def extract(self, *archives, **options):
        extractor = Extractor(self.out, **options)
        for archive in archives:
            extractor.add(archive)
        extractor.run()
        return extractor

    def files(self):
        found = {}
        for path in sorted(self.out.rglob("*")):
            name = path.relative_to(self.out).as_posix()
            found[name] = path.read_bytes() if path.is_file() else None
        return found

    def test_suffix_names(self):
        nested = ArchiveDirectory(name="docs")
        nested.append(make_file("read_me.t", b"hello"))
        archive = make_archive(
            make_file("main.o", b"\x00\x20\x60", CarRecordType.PRGFILE),
            nested,
            ArchiveDirectory(name="empty"),
        )
        extractor = self.extract(archive)
        self.assertEqual(extractor.warnings, [])
        self.assertEqual(
            self.files(),
            {
                "app": None,
                "app/docs": None,
                "app/docs/read_me.t,seq": b"hello",
                "app/empty": None,
                "app/main.o,prg": b"\x00\x20\x60",
            },
        )

    def test_plain_names_filters_and_empty_directories(self):
        archive = make_archive(
            make_file("main.o", b"prg", CarRecordType.PRGFILE),
            make_file("about.t", b"seq"),
            ArchiveDirectory(name="empty"),
        )
        self.extract(
            archive,
            names=NameStyle.PLAIN,
            file_types=[CarRecordType.SEQFILE],
            empty_dirs=False,
        )
        self.assertEqual(self.files(), {"app": None, "app/about.t": b"seq"})

    def test_case_collision_warning(self):
        archive = make_archive(make_file("RS.lib.r", b"1"), make_file("rS.lib.r", b"2"))
        self.assertEqual(
            case_collisions(archive.root), [("app", ["RS.lib.r", "rS.lib.r"])]
        )
        extractor = self.extract(archive)
        (warning,) = extractor.warnings
        self.assertIn("'RS.lib.r' and 'rS.lib.r' differ only by case", warning)
        # whichever the file system keeps, the last one extracted is what it holds
        self.assertEqual((self.out / "app" / "rS.lib.r,seq").read_bytes(), b"2")

    def test_wrap_keeps_names_that_differ_by_case(self):
        archive = make_archive(
            make_file("RS.lib.r", b"1", CarRecordType.PRGFILE),
            make_file("rS.lib.r", b"2", CarRecordType.PRGFILE),
            make_file("about.t", b"3"),
        )
        extractor = self.extract(archive, names=NameStyle.X00)
        self.assertEqual(extractor.warnings, [])

        def wrapped(name, data):
            header = b"C64File\0" + name.ljust(17, b"\0") + b"\0"
            self.assertEqual(len(header), 26)
            return header + data

        self.assertEqual(
            self.files(),
            {
                "app": None,
                "app/RS.lib.r.P00": wrapped(b"\xd2\xd3.LIB.R", b"1"),
                "app/rS.lib.r.P01": wrapped(b"R\xd3.LIB.R", b"2"),
                "app/about.t.S00": wrapped(b"ABOUT.T", b"3"),
            },
        )
        # extracting again finds each file by the C64 name in its header
        before = self.files()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.extract(archive, names=NameStyle.X00)
        self.extract(archive, names=NameStyle.X00, existing=Existing.FORCE)
        self.assertEqual(self.files(), before)

    def test_ultimate_names(self):
        cases = {
            "booter": "BOOTER",
            "File Manager": "{C6}ILE {CD}ANAGER",
            "NESTester": "{CEC5D3D4}ESTER",
            "TestGround": "{D4}EST{C7}ROUND",
            "PETSCII": "{D0C5D4D3C3C9C9}",
            "i2c.lib.cas_fe.r": "I2C.LIB.CAS{A4}FE.R",
            ".memos": "{2E}MEMOS",
            "a.b": "A.B",
            'a:b*c?"': "A{3A}B{2A}C{3F22}",
            "micromon$c.49152": "MICROMON$C.49152",
            # the rest are names a Commodore 64 Ultimate created (firmware 0.1 API)
            "..dd": "{2E}.DD",
            " leadsp": " LEADSP",
            "trailsp ": "TRAILSP ",
            "traildot.": "TRAILDOT.",
            "x[]y": "X[]Y",
            "a<b>c": "A{3C}B{3E}C",
            "a\u00a3b": "A{5C}B",
            "end.prg": "END.PRG{}",
            "ens.seq": "ENS.SEQ{}",
            "enu.usr": "ENU.USR{}",
            "enr.rel": "ENR.REL{}",
            "end.d64": "END.D64",
            "ent.txt": "ENT.TXT",
            "enl.PRG": "ENL.{D0D2C7}",
            "AAAAAAAAAAAAAAAA": "{C1C1C1C1C1C1C1C1C1C1C1C1C1C1C1C1}",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(ultimate_name(name), expected)
                self.assertEqual(parse_ultimate_name(expected), name)
        with self.assertRaises(ValueError):
            ultimate_name("")

    def test_parse_ultimate_names(self):
        seq, prg = CarRecordType.SEQFILE, CarRecordType.PRGFILE
        # host names, and how a Commodore 64 Ultimate listed them
        cases = {
            "UP1.REL.seq": ("up1.rel", seq),
            "UP2.REL{}.seq": ("up2.rel", seq),
            "UP3{2A}{3F}{3A}{2C}{3D}.seq": ("up3*?:,=", seq),
            "UP4.PRG": ("up4", prg),
            "up5lower.seq": ("up5lower", seq),
            "UP7.PRG.seq": ("up7.prg", seq),
            "UP8": ("up8", None),
            "UP9{2A3F}.SEQ": ("up9*?", seq),
            "UPA.D64{}.seq": ("upa.d64", seq),
            "HELLO.PRG{}.prg": ("hello.prg", prg),
            "{C6}OO.seq": ("Foo", seq),
        }
        for host, expected in cases.items():
            with self.subTest(host=host):
                self.assertEqual(parse_ultimate_file_name(host), expected)
        self.assertEqual(parse_ultimate_name("DIR.PRG{}"), "dir.prg")
        self.assertEqual(parse_ultimate_name("DIR.PRG"), "dir.prg")
        for host in ("A{C}B", "A{B", "caf\u00e9", "A~B", "{00}", "A}B"):
            with self.subTest(host=host):
                with self.assertRaisesRegex(ValueError, "Ultimate's format"):
                    parse_ultimate_name(host)
        with self.assertRaisesRegex(ValueError, "files of this type"):
            parse_ultimate_file_name("DATA.usr")

    def test_parse_x00(self):
        header = b"C64File\0" + b"R\xd3.LIB.R".ljust(17, b"\0") + b"\0"
        self.assertEqual(
            parse_x00("rS.lib.r.P01", header + b"data"),
            ("rS.lib.r", CarRecordType.PRGFILE, b"data"),
        )
        self.assertEqual(
            parse_x00("anything.s00", header), ("rS.lib.r", CarRecordType.SEQFILE, b"")
        )
        self.assertIsNone(parse_x00("rS.lib.r.prg", header + b"data"))
        self.assertIsNone(parse_x00("notes.P00", b"just some text that is long enough"))
        self.assertIsNone(parse_x00("short.P00", header[:20]))
        with self.assertRaisesRegex(ValueError, "files of this type"):
            parse_x00("data.U00", header)
        nested = ArchiveDirectory(name="Help")
        nested.append(make_file("..", b"dots"))
        base = make_archive(
            make_file("RS.lib.r", b"1", CarRecordType.PRGFILE),
            make_file("rS.lib.r", b"2", CarRecordType.PRGFILE),
            make_file("old.t", b"old"),
            nested,
            root="os",
        )
        update = make_archive(
            make_file("old.t", file_type=CarRecordType.SCRATCH),
            make_file("rS.lib.r", b"3"),
            root="b 1.01  <- 1.0",
            archive_type=CarArchiveType.INSTALL,
        )
        extractor = self.extract(base, update, names=NameStyle.ULTIMATE, scratch=True)
        self.assertEqual(extractor.warnings, [])
        self.assertEqual(
            self.files(),
            {
                "OS": None,
                "OS/R{D3}.LIB.R.seq": b"3",
                "OS/{C8}ELP": None,
                "OS/{C8}ELP/{2E}..seq": b"dots",
                "OS/{D2D3}.LIB.R.prg": b"1",
            },
        )

    def test_existing_files(self):
        archive = make_archive(make_file("a.t", b"new"), make_file("b.t", b"new"))
        (self.out / "app").mkdir(parents=True)
        (self.out / "app" / "b.t,seq").write_bytes(b"old")
        with self.assertRaisesRegex(ValueError, "b.t,seq already exists"):
            self.extract(archive)
        # nothing is written when the extraction cannot be completed
        self.assertEqual(self.files(), {"app": None, "app/b.t,seq": b"old"})
        self.extract(archive, existing=Existing.SKIP)
        self.assertEqual((self.out / "app" / "a.t,seq").read_bytes(), b"new")
        self.assertEqual((self.out / "app" / "b.t,seq").read_bytes(), b"old")
        self.extract(archive, existing=Existing.FORCE)
        self.assertEqual((self.out / "app" / "b.t,seq").read_bytes(), b"new")

    def test_later_archives_replace_earlier_ones(self):
        first = make_archive(make_file("a.t", b"old"), make_file("keep.t", b"keep"))
        second = make_archive(make_file("a.t", b"new", CarRecordType.PRGFILE))
        self.extract(first, second)
        self.assertEqual(
            self.files(),
            {"app": None, "app/a.t,prg": b"new", "app/keep.t,seq": b"keep"},
        )

    def test_install_archives_and_scratching(self):
        base = make_archive(
            make_file("old.t", b"old"), make_file("notes.t", b"1"), root="os"
        )
        update = make_archive(
            make_file("old.t", file_type=CarRecordType.SCRATCH),
            make_file("notes.t", file_type=CarRecordType.SCRATCH),
            make_file("notes.t", b"2"),
            root="b 1.01  <- 1.0",
            archive_type=CarArchiveType.INSTALL,
        )
        extractor = self.extract(base, update)
        self.assertEqual(len(extractor.warnings), 1)
        self.assertIn("2 file(s) marked for scratching", extractor.warnings[0])
        self.assertIn("os/old.t", extractor.warnings[0])
        self.assertEqual(
            self.files(),
            {"os": None, "os/notes.t,seq": b"2", "os/old.t,seq": b"old"},
        )
        for names in (NameStyle.SUFFIX, NameStyle.PLAIN, NameStyle.X00):
            with self.subTest(names=names):
                temporary = tempfile.TemporaryDirectory()
                self.addCleanup(temporary.cleanup)
                self.out = Path(temporary.name)
                extractor = self.extract(base, update, names=names, scratch=True)
                self.assertEqual(extractor.warnings, [])
                files = [name for name, data in self.files().items() if data]
                self.assertEqual(len(files), 1)
                self.assertTrue(files[0].startswith("os/notes.t"))
        self.extract(update, system="c64os", scratch=True)
        self.assertIn("c64os/notes.t,seq", self.files())

    def test_unusable_names(self):
        for name in ("..", ".", "a/b", "a\rb"):
            with self.subTest(name=name):
                archive = make_archive(make_file(name, b"data"))
                with self.assertRaisesRegex(ValueError, "cannot be used as a file"):
                    self.extract(archive)
                self.assertFalse(self.out.exists())

    def test_symbolic_links_are_not_followed(self):
        elsewhere = self.out.parent / "elsewhere"
        elsewhere.mkdir()
        self.out.mkdir()
        try:
            (self.out / "app").symlink_to(elsewhere, target_is_directory=True)
        except OSError:
            self.skipTest("cannot create symbolic links")
        with self.assertRaisesRegex(ValueError, "not a directory"):
            self.extract(make_archive(make_file("a.t", b"data")))
        self.assertEqual(os.listdir(elsewhere), [])
