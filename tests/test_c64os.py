import unittest

from c64os_util import c64os
from c64os_util.car import (
    ArchiveDirectory,
    ArchiveFile,
    C64Archive,
    CarArchiveType,
    CarRecordType,
)

# the updater from the C64 OS 1.09 update: it sends one copy command to the drive
UPDATER = bytes.fromhex(
    "00504c335043" + b"/SETTINGS/:XFERS.PATH.T=/SETTINGS/:DOCS.PATH.T".hex() + "00"
    "20ccffa27c20c9ffa000b90350f00620d2ffc8d0f520ccff1860"
)


def make_archive(root, archive_type, tree):
    def build(name, content):
        if isinstance(content, dict):
            record = ArchiveDirectory(name=name)
            for child_name, child in content.items():
                record.append(build(child_name, child))
            return record
        if content is None:
            return ArchiveFile(name=name, file_type=CarRecordType.SCRATCH)
        record = ArchiveFile(name=name)
        record.write(content)
        return record

    archive = C64Archive(archive_type=archive_type)
    archive.root = build(root, tree)
    return archive


def make_update(old, new, **extra):
    tree = {"settings": {"version.t": new.encode() + b"\r"}, **extra}
    return make_archive(f"x {new}  <- {old}", CarArchiveType.INSTALL, tree)


class TestC64OS(unittest.TestCase):
    def test_update(self):
        archive = make_update(
            "1.08",
            "1.09",
            temporary={"updater": UPDATER},
            utilities={"Installer": b"code"},
            docs={"old.t": None},
        )
        report = c64os.inspect(archive, "1.09.update.car")
        self.assertEqual(report.label, "x 1.09  <- 1.08")
        self.assertEqual((report.from_version, report.to_version), ("1.08", "1.09"))
        self.assertEqual(report.system_version, "1.09")
        self.assertEqual((report.directories, report.files), (4, 3))
        self.assertEqual(report.scratched, ["docs/old.t"])
        self.assertTrue(report.replaces_installer)
        self.assertEqual(report.updater_size, len(UPDATER))
        self.assertEqual(
            report.updater_text, ["c/settings/:xfers.path.t=/settings/:docs.path.t"]
        )
        self.assertEqual(len(report.notes()), 2)
        (warning,) = report.warnings()
        self.assertIn("updater program (temporary/updater", warning)
        self.assertIn("xfers.path.t", warning)

    def test_plain_archives_have_nothing_to_report(self):
        tree = {"temporary": {"updater": UPDATER}, "RS.r": b"1", "rS.r": b"2"}
        report = c64os.inspect(make_archive("app", CarArchiveType.GENERAL, tree))
        self.assertFalse(report.has_updater)
        self.assertIsNone(report.label)
        self.assertEqual(report.notes(), [])
        (warning,) = report.warnings()
        self.assertIn("'RS.r', 'rS.r' differ only by case", warning)
        report = c64os.inspect(C64Archive())
        self.assertEqual((report.warnings(), report.files), ([], 0))

    def test_mismatched_version(self):
        archive = make_update("1.0", "1.01")
        archive.root["settings"]["version.t"].write(b"junk")
        (warning,) = c64os.inspect(archive).warnings()
        self.assertIn("labelled as an update to 1.01", warning)

    def test_sequence(self):
        restore = make_archive(
            "os", CarArchiveType.RESTORE, {"settings": {"version.t": b"1.0\r"}}
        )
        first = make_update("1.0", "1.01")
        second = make_update("1.01", "1.02")
        with_updater = make_update("1.01", "1.02", temporary={"updater": UPDATER})
        patch = make_archive("1.02 Patch 1", CarArchiveType.INSTALL, {"a": b"1"})

        def check(*archives):
            reports = [c64os.inspect(a, f"#{i}") for i, a in enumerate(archives)]
            return c64os.check_sequence(reports)

        self.assertEqual(check(restore, first), [])
        self.assertEqual(check(first), [])
        (problem,) = check(restore, second)
        self.assertIn("#1 updates 1.01 to 1.02", problem)
        self.assertIn("leave the system at 1.0", problem)
        (problem,) = check(second, first)
        self.assertIn("#1 updates 1.0 to 1.01", problem)
        problems = check(restore, first, with_updater, patch)
        self.assertEqual(len(problems), 2)
        self.assertIn("#3 does not say which version", problems[0])
        self.assertIn("updater programs in #2", problems[1])
