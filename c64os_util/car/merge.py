"""
Combining archives and directories of records.
"""

import typing

from .archive import C64Archive
from .common import CarArchiveType, CarRecordType
from .record import ArchiveDirectory, ArchiveRecord


def _is_scratch(record: ArchiveRecord) -> bool:
    return record.record_type == CarRecordType.SCRATCH


def _find(
    directory: ArchiveDirectory, name: str, scratch: bool
) -> typing.Optional[int]:
    for index, child in enumerate(directory):
        if child.name == name and _is_scratch(child) == scratch:
            return index
    return None


def merge_records(
    target: ArchiveDirectory,
    records: typing.Iterable[ArchiveRecord],
    keep_scratch: bool = True,
    replace: bool = True,
):
    """
    Add records to a directory, the way that installing them over the directory's
    present contents would. A directory is merged with the directory of the same
    name, a file takes the place of the file of the same name, and a SCRATCH record
    removes the file it names.

    File records are not copied: the target ends up sharing them with their source.

    :param target: The directory to add to.
    :param records: The records to add.
    :param keep_scratch: Whether the target is to hold SCRATCH records itself (as an
        update does), or only have them carried out.
    :param replace: Whether a file may take the place of one already in the target.
    """
    for record in records:
        index = _find(target, record.name, scratch=False)
        if _is_scratch(record):
            if index is not None:
                if isinstance(target[index], ArchiveDirectory):
                    raise ValueError(
                        f"cannot scratch {record.name} in {target.name}: "
                        "it is a directory"
                    )
                del target[index]
            if keep_scratch and _find(target, record.name, scratch=True) is None:
                target.append(record)
        elif isinstance(record, ArchiveDirectory):
            if index is None:
                target.append(ArchiveDirectory(name=record.name))
                index = len(target) - 1
            elif not isinstance(target[index], ArchiveDirectory):
                raise ValueError(
                    f"{record.name} is a file in {target.name}, "
                    "but a directory in what is added to it"
                )
            merge_records(target[index], record, keep_scratch, replace)
        elif index is None:
            target.append(record)
        elif isinstance(target[index], ArchiveDirectory):
            raise ValueError(
                f"{record.name} is a directory in {target.name}, "
                "but a file in what is added to it"
            )
        elif not replace:
            raise ValueError(f"{target.name} already contains {record.name}")
        else:
            del target[index]
            target.insert(index, record)


def sort_records(directory: ArchiveDirectory):
    """
    Sort the contents of a directory by name, and those of the directories below it.
    A SCRATCH record stays ahead of the file it shares its name with.
    """
    list.sort(directory, key=lambda record: (record.name, not _is_scratch(record)))
    for child in directory:
        if isinstance(child, ArchiveDirectory):
            sort_records(child)


def merge(
    archives: typing.Sequence[C64Archive],
    archive_type: typing.Optional[CarArchiveType] = None,
) -> C64Archive:
    """
    Combine archives into a new one, applying them in the order given.

    The first archive provides the root directory. An INSTALL archive that follows
    has its contents added to that root, since its own root record is only a label.
    Any other archive must have a root of the same name. The result holds SCRATCH
    records only if it is an INSTALL archive itself; otherwise they are carried out.

    :param archives: The archives.
    :param archive_type: The type of the result (defaults to that of the first).
    :return: The combined archive. It shares its file records with the originals.
    """
    if not archives:
        raise ValueError("there are no archives to merge")
    roots = []
    for archive in archives:
        if not isinstance(archive.root, ArchiveDirectory):
            raise ValueError("only archives of a directory can be merged")
        roots.append(archive.root)
    first = archives[0]
    if archive_type is None:
        archive_type = first.header.archive_type
    result = C64Archive(archive_type=archive_type, note=first.header.note)
    result.header.version = max(archive.header.version for archive in archives)
    target = ArchiveDirectory(name=roots[0].name)
    result.root = target
    keep_scratch = archive_type == CarArchiveType.INSTALL
    for index, (archive, root) in enumerate(zip(archives, roots)):
        is_update = archive.header.archive_type == CarArchiveType.INSTALL
        if index and not is_update and root.name != target.name:
            raise ValueError(
                f"cannot merge the directory {root.name} "
                f"into {target.name}: their names differ"
            )
        merge_records(target, root, keep_scratch=keep_scratch)
    return result
