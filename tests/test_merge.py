import unittest

from c64os_util.car import (
    ArchiveDirectory,
    ArchiveFile,
    C64Archive,
    CarArchiveType,
    CarRecordType,
)
from c64os_util.car.merge import merge, merge_records, sort_records


def build(name, content):
    if isinstance(content, dict):
        record = ArchiveDirectory(name=name)
        for child_name, child in content.items():
            record.append(build(child_name.lstrip("-"), child))
        return record
    if content is None:
        return ArchiveFile(name=name, file_type=CarRecordType.SCRATCH)
    record = ArchiveFile(name=name)
    record.write(content)
    return record


def make_archive(root, archive_type, tree, version=3):
    archive = C64Archive(archive_type=archive_type, note=root)
    archive.header.version = version
    archive.root = build(root, tree)
    return archive


def tree(record):
    if isinstance(record, ArchiveDirectory):
        return [(child.name, tree(child)) for child in record]
    if record.record_type == CarRecordType.SCRATCH:
        return None
    return record.getvalue()


class TestMerge(unittest.TestCase):
    def test_records(self):
        target = build("os", {"a": b"1", "d": {"x": b"2", "y": b"3"}, "b": b"4"})
        added = build("u", {"a": b"new", "d": {"y": None, "z": b"5"}, "b": None})
        merge_records(target, added)
        self.assertEqual(
            tree(target),
            [
                ("a", b"new"),
                ("d", [("x", b"2"), ("y", None), ("z", b"5")]),
                ("b", None),
            ],
        )
        # a scratched file can be added again, after its scratch record
        merge_records(target, build("u", {"-b": None, "b": b"again"}))
        self.assertEqual(tree(target)[2:], [("b", None), ("b", b"again")])
        merge_records(target, build("u", {"b": None}), keep_scratch=False)
        self.assertEqual(tree(target)[2:], [("b", None)])

    def test_scratch_records_carried_out(self):
        target = build("os", {"a": b"1", "d": {"x": b"2"}})
        merge_records(
            target, build("u", {"a": None, "new": {"gone": None}}), keep_scratch=False
        )
        self.assertEqual(tree(target), [("d", [("x", b"2")]), ("new", [])])

    def test_conflicts(self):
        for added in ({"a": {}}, {"d": b"1"}, {"d": None}):
            target = build("os", {"a": b"1", "d": {}})
            with self.assertRaises(ValueError):
                merge_records(target, build("u", added))
        target = build("os", {"a": b"1", "d": {}})
        with self.assertRaisesRegex(ValueError, "os already contains a"):
            added = build("u", {"d": {"n": b"2"}, "a": b"3"})
            merge_records(target, added, replace=False)
        self.assertEqual(tree(target), [("a", b"1"), ("d", [("n", b"2")])])

    def test_sort(self):
        target = build("os", {"b": b"1", "d": {"z": b"", "y": b""}, "a": b""})
        target.append(build("b", None))
        sort_records(target)
        self.assertEqual(
            tree(target),
            [("a", b""), ("b", None), ("b", b"1"), ("d", [("y", b""), ("z", b"")])],
        )

    def test_restore_with_updates(self):
        restore = make_archive(
            "os", CarArchiveType.RESTORE, {"a": b"1", "b": b"2"}, version=2
        )
        update = make_archive(
            "x 2 <- 1", CarArchiveType.INSTALL, {"a": None, "c": b"3"}
        )
        result = merge([restore, update])
        self.assertEqual(result.header.archive_type, CarArchiveType.RESTORE)
        self.assertEqual((result.header.version, result.header.note), (3, "os"))
        self.assertEqual(result.root.name, "os")
        self.assertEqual(tree(result.root), [("b", b"2"), ("c", b"3")])
        # the originals are left as they were
        self.assertEqual(tree(restore.root), [("a", b"1"), ("b", b"2")])
        self.assertEqual(merge([restore]).header.version, 2)

    def test_updates(self):
        first = make_archive("x 2 <- 1", CarArchiveType.INSTALL, {"a": b"1", "b": b"2"})
        second = make_archive("x 3 <- 2", CarArchiveType.INSTALL, {"a": None})
        result = merge([first, second])
        self.assertEqual(result.header.archive_type, CarArchiveType.INSTALL)
        self.assertEqual(tree(result.root), [("b", b"2"), ("a", None)])
        result = merge([first, second], archive_type=CarArchiveType.GENERAL)
        self.assertEqual(tree(result.root), [("b", b"2")])

    def test_general_archives(self):
        one = make_archive("app", CarArchiveType.GENERAL, {"a": b"1"})
        two = make_archive("app", CarArchiveType.GENERAL, {"b": b"2"})
        other = make_archive("other", CarArchiveType.GENERAL, {"b": b"2"})
        self.assertEqual(tree(merge([one, two]).root), [("a", b"1"), ("b", b"2")])
        with self.assertRaisesRegex(ValueError, "names differ"):
            merge([one, other])
        single = C64Archive()
        single.root = ArchiveFile(name="file")
        for archives in ([], [single], [one, single], [one, C64Archive()]):
            with self.assertRaises(ValueError):
                merge(archives)
