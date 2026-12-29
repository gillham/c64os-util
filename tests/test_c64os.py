import unittest

from c64os_util import c64os
from c64os_util.car import (
    ArchiveDirectory,
    ArchiveFile,
    C64Archive,
    CarArchiveType,
    CarRecordType,
)
from c64os_util.util import LC_CODEC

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


COMPONENTS = ";First run updater\ro/temporary/:updater\r\rl/library/:memmap.o\r".encode(
    LC_CODEC
)


class TestMerge(unittest.TestCase):
    def setUp(self):
        self.restore = make_archive(
            "os",
            CarArchiveType.RESTORE,
            {"settings": {"version.t": b"1.0\r"}, "stale": b"1"},
        )
        self.first = make_update(
            "1.0", "1.01", temporary={"updater": b"first"}, stale=None
        )
        self.first.root["settings"].append(ArchiveFile(name="components.t"))
        self.first.root["settings"]["components.t"].write(COMPONENTS)
        self.second = make_update("1.01", "1.02", temporary={"updater": b"second"})
        self.third = make_update("1.02", "1.03", temporary={"updater": b"third"})

    def merge(self, *archives, **options):
        names = [f"#{index}" for index in range(len(archives))]
        return c64os.merge(archives, names, **options)

    def test_restore_with_updates(self):
        archive, warnings = self.merge(self.restore, self.first, self.second)
        self.assertEqual(archive.header.archive_type, CarArchiveType.RESTORE)
        self.assertEqual(archive.root.name, "os")
        self.assertNotIn("stale", archive.root)
        self.assertEqual(archive.root["settings"]["version.t"].getvalue(), b"1.02\r")
        self.assertEqual(
            [(r.name, r.getvalue()) for r in archive.root["temporary"]],
            [("updater", b"second")],
        )
        self.assertEqual(len(warnings), 2)
        self.assertIn("updater program in #1 is replaced by the one in #2", warnings[0])
        self.assertIn("C64 OS will run it the first time", warnings[1])

    def test_updater_that_nothing_runs(self):
        _, (warning,) = self.merge(self.restore, make_update("1.0", "1.02"), self.third)
        self.assertIn("has no settings/components.t", warning)
        components = self.first.root["settings"]["components.t"]
        components.seek(0)
        components.write(COMPONENTS.replace(b"\rO/", b"\r#O/"))
        _, (warning,) = self.merge(self.restore, self.first)
        self.assertIn("its settings/components.t does not list it", warning)

    def test_updates(self):
        archive, warnings = self.merge(self.first, self.second, self.third)
        self.assertEqual(archive.header.archive_type, CarArchiveType.INSTALL)
        self.assertEqual(archive.root.name, "x 1.03  <- 1.0")
        self.assertEqual(len(warnings), 2)
        report = c64os.inspect(archive)
        self.assertEqual(report.system_version, "1.03")
        self.assertEqual(report.scratched, ["stale"])
        self.assertEqual(report.warnings()[1:], [])

    def test_chained_updaters(self):
        archive, (_, warning) = self.merge(
            self.restore, self.first, self.second, self.third, chain_updaters=True
        )
        self.assertIn("updater-1.01, updater-1.02, updater", warning)
        self.assertEqual(
            [(r.name, r.getvalue()) for r in archive.root["temporary"]],
            [
                ("updater-1.01", b"first"),
                ("updater-1.02", b"second"),
                ("updater", b"third"),
            ],
        )
        self.assertEqual(
            archive.root["settings"]["components.t"].getvalue(),
            COMPONENTS.replace(
                b"\r",
                "\ro/temporary/:updater-1.01\ro/temporary/:updater-1.02\r".encode(
                    LC_CODEC
                ),
                1,
            ),
        )
        self.assertEqual(len(archive.root["settings"]), 2)

    def test_chaining_needs_the_component_list(self):
        with self.assertRaisesRegex(ValueError, "cannot chain updaters"):
            self.merge(self.second, self.third, chain_updaters=True)
        # nothing to chain: a single updater stays where it is
        archive, warnings = self.merge(self.third, chain_updaters=True)
        self.assertEqual(warnings, [])
        self.assertEqual(archive.root["temporary"]["updater"].getvalue(), b"third")

    def test_chained_names(self):
        odd = make_archive(
            "Patch", CarArchiveType.INSTALL, {"temporary": {"updater": b"odd"}}
        )
        again = make_update("1.01", "1.01", temporary={"updater": b"again"})
        archive, _ = self.merge(
            self.first, odd, again, self.second, chain_updaters=True
        )
        self.assertEqual(
            [r.name for r in archive.root["temporary"]],
            ["updater-1.01", "updater-1", "updater-2", "updater"],
        )

    def test_order(self):
        with self.assertRaisesRegex(ValueError, "#1 updates 1.02 to 1.03.*--force"):
            self.merge(self.first, self.third)
        archive, warnings = self.merge(self.first, self.third, force=True)
        self.assertIn("#1 updates 1.02 to 1.03", warnings[0])
        self.assertEqual(archive.root.name, "x 1.03  <- 1.0")
        patch = make_archive("Patch", CarArchiveType.INSTALL, {"a": b"1"})
        archive, (warning,) = self.merge(make_update("1.0", "1.01"), patch)
        self.assertIn("#1 does not say which version", warning)
        self.assertEqual(archive.root.name, "x 1.01  <- 1.0")
