"""
Knowledge about how C64 OS itself uses archives.

The archive format does not care what is inside an archive, but C64 OS gives meaning
to some of the contents of its own RESTORE and INSTALL (update) archives. This module
recognises those, so that tools can warn when treating such an archive as a plain
collection of files would lose something.
"""

import dataclasses
import re
import typing

from .car import ArchiveDirectory, ArchiveRecord, C64Archive, CarArchiveType
from .car.common import CarRecordType
from .car.extract import case_collisions
from .util import LC_CODEC

#: A program that C64 OS runs when it installs the update which contains it.
UPDATER_PATH = ("temporary", "updater")
#: The utility that installs updates; some updates replace it.
INSTALLER_PATH = ("utilities", "Installer")
#: Holds the system version, e.g. ``1.07``.
VERSION_PATH = ("settings", "version.t")
#: The root record of an update is a label such as ``k 1.07  <- 1.06``.
LABEL_PATTERN = re.compile(r"^\s*\S\s+(?P<to>\S+)\s*<-\s*(?P<from>\S+)\s*$")

JMP_ABSOLUTE = 0x4C


def _find(
    root: typing.Optional[ArchiveRecord], parts: typing.Iterable[str]
) -> typing.Optional[ArchiveRecord]:
    record = root
    for part in parts:
        if not isinstance(record, ArchiveDirectory):
            return None
        record = record.get_child(part)
    return record


def updater_strings(data: bytes) -> typing.List[str]:
    """
    Get the readable text embedded in an updater program. Updaters work by sending
    commands to the disk drive, so the text shows which files they touch.

    :param data: The contents of the updater (a PRG file, with its load address).
    :return: The runs of text found.
    """
    data = data[2:]
    if data[:1] == bytes([JMP_ABSOLUTE]):
        data = data[3:]
    return [run.decode(LC_CODEC) for run in re.findall(rb"[\x20-\x5a]{6,}", data)]


@dataclasses.dataclass
class ArchiveReport:  # pylint: disable=R0902
    """
    What an archive contains, as far as C64 OS is concerned.
    """

    name: str
    archive: C64Archive
    directories: int = 0
    files: int = 0
    size: int = 0
    scratched: typing.List[str] = dataclasses.field(default_factory=list)
    label: typing.Optional[str] = None
    from_version: typing.Optional[str] = None
    to_version: typing.Optional[str] = None
    system_version: typing.Optional[str] = None
    updater_size: typing.Optional[int] = None
    updater_text: typing.List[str] = dataclasses.field(default_factory=list)
    replaces_installer: bool = False
    collisions: typing.List[typing.Tuple[str, typing.List[str]]] = dataclasses.field(
        default_factory=list
    )

    @property
    def has_updater(self) -> bool:
        """
        Check whether the archive contains an updater program.
        """
        return self.updater_size is not None

    def notes(self) -> typing.List[str]:
        """
        Get remarks about the archive which are worth knowing, but are not problems.
        """
        notes = []
        if self.scratched:
            notes.append(
                f"marks {len(self.scratched)} file(s) for scratching: "
                + ", ".join(self.scratched)
            )
        if self.replaces_installer:
            path = "/".join(INSTALLER_PATH)
            notes.append(f"replaces the Installer utility ({path})")
        return notes

    def warnings(self) -> typing.List[str]:
        """
        Get the ways in which handling this archive as plain files would go wrong.
        """
        warnings = []
        if self.has_updater:
            path = "/".join(UPDATER_PATH)
            warning = (
                f"contains an updater program ({path}, {self.updater_size} bytes), "
                "which C64 OS runs when it installs this update. Extracting or "
                "merging the archive does not do what the updater does."
            )
            if self.updater_text:
                warning += " Text inside it: " + " ".join(self.updater_text)
            warnings.append(warning)
        if None not in (self.to_version, self.system_version):
            if self.to_version != self.system_version:
                warnings.append(
                    f"is labelled as an update to {self.to_version}, but its "
                    f"{'/'.join(VERSION_PATH)} says {self.system_version}"
                )
        for path, names in self.collisions:
            warnings.append(
                f"{path}: {', '.join(repr(name) for name in names)} differ only by "
                "case, so they cannot be extracted side by side on a case-insensitive "
                "file system unless wrapped (extract --wrap)"
            )
        return warnings


def inspect(archive: C64Archive, name: str = "") -> ArchiveReport:
    """
    Examine an archive.

    :param archive: The archive.
    :param name: What to call the archive in messages (usually its file name).
    :return: A report on the archive.
    """
    report = ArchiveReport(name=name, archive=archive)
    root = archive.root
    if root is None:
        return report

    def count(record: ArchiveRecord, path: str):
        if isinstance(record, ArchiveDirectory):
            report.directories += 1
            for child in record:
                count(child, f"{path}/{child.name}" if path else child.name)
        elif record.record_type == CarRecordType.SCRATCH:
            report.scratched.append(path)
        else:
            report.files += 1
            report.size += record.size

    is_update = archive.header.archive_type == CarArchiveType.INSTALL
    # the root of an update is a label, not a directory that gets created
    count(root, "" if is_update else root.name)
    if isinstance(root, ArchiveDirectory):
        report.collisions = case_collisions(root)
    if is_update:
        report.directories -= isinstance(root, ArchiveDirectory)
        report.label = root.name
        match = LABEL_PATTERN.match(root.name)
        if match is not None:
            report.to_version = match["to"]
            report.from_version = match["from"]
        updater = _find(root, UPDATER_PATH)
        if updater is not None and not isinstance(updater, ArchiveDirectory):
            report.updater_size = updater.size
            report.updater_text = updater_strings(updater.getvalue())
        report.replaces_installer = _find(root, INSTALLER_PATH) is not None
    if archive.header.archive_type != CarArchiveType.GENERAL:
        version = _find(root, VERSION_PATH)
        if version is not None and not isinstance(version, ArchiveDirectory):
            text = version.getvalue().decode(LC_CODEC, errors="replace")
            report.system_version = text.strip() or None
    return report


def check_sequence(reports: typing.Sequence[ArchiveReport]) -> typing.List[str]:
    """
    Check that a series of archives (typically a RESTORE archive followed by updates)
    can be applied one after another, in the order given.

    :param reports: Reports on the archives, in order.
    :return: The problems found.
    """
    problems = []
    current = None
    for report in reports:
        archive_type = report.archive.header.archive_type
        if archive_type == CarArchiveType.RESTORE:
            current = report.system_version
        if archive_type != CarArchiveType.INSTALL:
            continue
        if report.to_version is None or report.from_version is None:
            problems.append(
                f"{report.name} does not say which version it applies to, so its "
                "place in the order cannot be checked"
            )
            continue
        if current is not None and report.from_version.lower() != current.lower():
            problems.append(
                f"{report.name} updates {report.from_version} to {report.to_version}, "
                f"but the archives before it leave the system at {current}"
            )
        current = report.to_version
    updaters = [report.name for report in reports if report.has_updater]
    if updaters and len(reports) > 1:
        problems.append(
            "the updater programs in " + ", ".join(updaters) + " still have to be "
            "run by C64 OS; a system or restore archive built from these files "
            "alone would lack their changes"
        )
    return problems
