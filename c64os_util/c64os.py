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

from .car import (
    ArchiveDirectory,
    ArchiveFile,
    ArchiveRecord,
    C64Archive,
    CarArchiveType,
)
from .car.common import CarRecordType
from .car.extract import case_collisions
from .car.merge import merge as merge_archives
from .car.record.header import ArchiveRecordHeader
from .util import LC_CODEC

#: A program that C64 OS runs once, when it first starts up after installing the
#: update which contains it.
UPDATER_PATH = ("temporary", "updater")
#: The utility that installs updates; some updates replace it.
INSTALLER_PATH = ("utilities", "Installer")
#: Lists what the booter loads and runs; from C64 OS 1.07 on, that includes the
#: updater (``o/temporary/:updater``: run it if it is there).
COMPONENTS_PATH = ("settings", "components.t")
#: The programs that start C64 OS and set it up, which go beside the system directory.
BOOT_PROGRAMS = (("c64tools", "c64os"), ("c64tools", "c64os setup"))
#: The boot component for the software IEC drive of the Ultimate 64 and Commodore 64
#: Ultimate. It is listed in ``components.t``, but commented out.
U64IEC_COMPONENT = "r/library/:u64iec.r"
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
                "which C64 OS runs the first time it starts up after installing "
                "this update. Extracting or merging the archive does not do what "
                "the updater does."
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
        if isinstance(updater, ArchiveFile):
            report.updater_size = updater.size
            report.updater_text = updater_strings(updater.getvalue())
        report.replaces_installer = _find(root, INSTALLER_PATH) is not None
    if archive.header.archive_type != CarArchiveType.GENERAL:
        version = _find(root, VERSION_PATH)
        if isinstance(version, ArchiveFile):
            text = version.getvalue().decode(LC_CODEC, errors="replace")
            report.system_version = text.strip() or None
    return report


def _copy(record: ArchiveFile, data: typing.Optional[bytes] = None) -> ArchiveFile:
    duplicate = ArchiveFile(name=record.name, file_type=record.file_type)
    duplicate.write(record.getvalue() if data is None else data)
    return duplicate


def _latest(
    archives: typing.Sequence[C64Archive],
    paths: typing.Iterable[typing.Tuple[str, ...]],
    system: str,
) -> typing.Dict[typing.Tuple[str, ...], ArchiveFile]:
    """
    Find the files that end up at the given paths of the system directory when
    archives are extracted one after another.
    """
    found: typing.Dict[typing.Tuple[str, ...], ArchiveFile] = {}
    for archive in archives:
        root = archive.root
        is_update = archive.header.archive_type == CarArchiveType.INSTALL
        if root is None or not (is_update or root.name == system):
            continue
        for path in paths:
            record = _find(root, path)
            if not isinstance(record, ArchiveFile):
                continue
            if record.record_type == CarRecordType.SCRATCH:
                found.pop(path, None)
            else:
                found[path] = record
    return found


def ultimate_boot_records(
    archives: typing.Sequence[C64Archive],
    system: str = "os",
    components: typing.Optional[ArchiveFile] = None,
) -> typing.Tuple[typing.List[ArchiveFile], ArchiveFile]:
    """
    Get what a system extracted from archives needs, beyond its own files, to start
    up from the software IEC drive of an Ultimate 64 or Commodore 64 Ultimate: the
    programs that start and set up C64 OS, which belong beside the system directory,
    and a ``settings/components.t`` that loads the driver for that drive.

    :param archives: The archives, in the order they are extracted.
    :param system: The name of the system directory.
    :param components: The ``settings/components.t`` to start from, if not the one
        in the archives (see :func:`chained_components`).
    :return: The programs, and the replacement for ``settings/components.t``.
    :raises: ValueError
    """
    found = _latest(archives, BOOT_PROGRAMS + (COMPONENTS_PATH,), system)
    if components is not None:
        found[COMPONENTS_PATH] = components
    paths = BOOT_PROGRAMS + (COMPONENTS_PATH,)
    missing = ["/".join(path) for path in paths if path not in found]
    if missing:
        raise ValueError(
            f"cannot make the system start up: the archives hold no {system}/"
            + f", {system}/".join(missing)
        )
    enabled = U64IEC_COMPONENT.encode(LC_CODEC)
    lines = found[COMPONENTS_PATH].getvalue().split(b"\r")
    stripped = [line.strip() for line in lines]
    if enabled not in stripped:
        if b"#" + enabled not in stripped:
            raise ValueError(
                f"cannot make the system start up: {'/'.join(COMPONENTS_PATH)} does "
                f"not mention {U64IEC_COMPONENT} (it comes with C64 OS 1.07)"
            )
        lines[stripped.index(b"#" + enabled)] = enabled
    replacement = _copy(found[COMPONENTS_PATH], b"\r".join(lines))
    return [_copy(found[path]) for path in BOOT_PROGRAMS], replacement


def _sequence(
    reports: typing.Sequence[ArchiveReport],
) -> typing.Iterator[typing.Tuple[bool, str]]:
    """
    Find the problems with the order of a series of archives. Each comes with a flag
    that tells whether the order is known to be wrong, rather than uncheckable.
    """
    current = None
    for report in reports:
        archive_type = report.archive.header.archive_type
        if archive_type == CarArchiveType.RESTORE:
            current = report.system_version
        if archive_type != CarArchiveType.INSTALL:
            continue
        if report.to_version is None or report.from_version is None:
            yield False, (
                f"{report.name} does not say which version it applies to, so its "
                "place in the order cannot be checked"
            )
            continue
        if current is not None and report.from_version.lower() != current.lower():
            yield True, (
                f"{report.name} updates {report.from_version} to {report.to_version}, "
                f"but the archives before it leave the system at {current}"
            )
        current = report.to_version


def check_sequence(reports: typing.Sequence[ArchiveReport]) -> typing.List[str]:
    """
    Check that a series of archives (typically a RESTORE archive followed by updates)
    can be applied one after another, in the order given.

    :param reports: Reports on the archives, in order.
    :return: The problems found.
    """
    problems = [problem for _, problem in _sequence(reports)]
    updaters = [report.name for report in reports if report.has_updater]
    if updaters and len(reports) > 1:
        problems.append(
            "the updater programs in " + ", ".join(updaters) + " still have to be "
            "run by C64 OS; a system or restore archive built from these files "
            "alone would lack their changes"
        )
    return problems


def _components(root: typing.Optional[ArchiveRecord]) -> typing.Optional[ArchiveFile]:
    record = _find(root, COMPONENTS_PATH)
    return record if isinstance(record, ArchiveFile) else None


def _component_line(name: str) -> bytes:
    return f"o/{UPDATER_PATH[0]}/:{name}".encode(LC_CODEC)


def runs_updater(root: typing.Optional[ArchiveRecord]) -> typing.Optional[bool]:
    """
    Check whether the boot components listed in a system directory include the
    updater, so that C64 OS runs ``temporary/updater`` when it starts up.

    :param root: The system directory.
    :return: Whether the updater is listed, or None if there is no list to look in.
    """
    components = _components(root)
    if components is None:
        return None
    lines = [line.strip() for line in components.getvalue().split(b"\r")]
    return _component_line(UPDATER_PATH[1]) in lines


def _chained_name(report: ArchiveReport, taken: typing.Collection[str]) -> str:
    version = report.to_version or ""
    if re.fullmatch(r"[0-9a-z.]{1,8}", version):
        name = f"{UPDATER_PATH[1]}-{version}"
        if name not in taken:
            return name
    number = 1
    while f"{UPDATER_PATH[1]}-{number}" in taken:
        number += 1
    return f"{UPDATER_PATH[1]}-{number}"


def chain_updaters(
    reports: typing.Sequence[ArchiveReport], chain: bool = True
) -> typing.Tuple[typing.List[str], typing.List[str]]:
    """
    Deal with the updater programs of a series of archives that are applied one
    after another. All of them would be ``temporary/updater``, so only the last one
    survives. Chaining keeps the earlier ones, by renaming their records in the
    archives; the new names then have to be listed in ``settings/components.t`` (see
    :func:`chained_components`) for C64 OS to run them.

    :param reports: Reports on the archives, in order.
    :param chain: Whether to rename the earlier updaters, or only warn about them.
    :return: The new names of the earlier updaters (none unless chaining), and
        warnings.
    """
    with_updater = [report for report in reports if report.has_updater]
    chained: typing.List[str] = []
    warnings = []
    for report in with_updater[:-1]:
        if not chain:
            warnings.append(
                f"the updater program in {report.name} is replaced by the one in "
                f"{with_updater[-1].name} and will never run (--chain-updaters "
                "keeps them all)"
            )
            continue
        updater = _find(report.archive.root, UPDATER_PATH)
        assert updater is not None
        updater.name = _chained_name(report, chained)
        chained.append(updater.name)
    if chained:
        warnings.append(
            "chained the updater programs to run in order when C64 OS starts up: "
            + ", ".join(chained + [UPDATER_PATH[1]])
            + ". Each then runs with all the files in place, not only those of its "
            "own update"
        )
    return chained, warnings


def chained_components(
    components: typing.Optional[ArchiveFile], names: typing.Sequence[str]
) -> ArchiveFile:
    """
    Add updaters to a list of boot components, ahead of the regular updater, so that
    C64 OS runs them all in order.

    :param components: The contents of ``settings/components.t``.
    :param names: The names of the extra updaters (see :func:`chain_updaters`).
    :return: The replacement for ``settings/components.t``.
    :raises: ValueError
    """
    regular = _component_line(UPDATER_PATH[1])
    lines = [] if components is None else components.getvalue().split(b"\r")
    stripped = [line.strip() for line in lines]
    if components is None or regular not in stripped:
        raise ValueError(
            f"cannot chain updaters: there is no {'/'.join(COMPONENTS_PATH)} that "
            f"runs {'/'.join(UPDATER_PATH)} (C64 OS 1.07 introduced updaters, and "
            "its update provides the file)"
        )
    position = stripped.index(regular)
    lines[position:position] = [_component_line(name) for name in names]
    return _copy(components, b"\r".join(lines))


def system_components(
    archives: typing.Sequence[C64Archive], system: str = "os"
) -> typing.Optional[ArchiveFile]:
    """
    Get the ``settings/components.t`` that a system extracted from archives ends up
    with.

    :param archives: The archives, in the order they are extracted.
    :param system: The name of the system directory.
    :return: The file, or None if the archives hold none.
    """
    return _latest(archives, [COMPONENTS_PATH], system).get(COMPONENTS_PATH)


def _merged_label(reports: typing.Sequence[ArchiveReport]) -> typing.Optional[str]:
    """
    Get the label for an update made from a series of updates: that of the last one,
    but updating from the version that the first one starts at.
    """
    first, last = reports[0], reports[-1]
    if first.from_version is None or last.label is None or last.to_version is None:
        return None
    label = re.sub(r"<-\s*\S+\s*$", lambda _: f"<- {first.from_version}", last.label)
    limit = ArchiveRecordHeader.MAX_NAME_SIZE
    return label if len(label.encode(LC_CODEC)) <= limit else None


def merge(  # pylint: disable=R0912,R0914
    archives: typing.Sequence[C64Archive],
    names: typing.Sequence[str],
    archive_type: typing.Optional[CarArchiveType] = None,
    chain: bool = False,
    force: bool = False,
) -> typing.Tuple[C64Archive, typing.List[str]]:
    """
    Combine archives into one (see :func:`c64os_util.car.merge.merge`), taking into
    account what C64 OS makes of them: updates have to follow on from each other, an
    update made from updates gets a label to match, and updater programs get in each
    other's way.

    All the updaters would be ``temporary/updater``, so only the last one survives.
    Chaining keeps the earlier ones under names of their own, and lists them in
    ``settings/components.t`` so that C64 OS runs each of them the first time it
    starts up. That renames records of the archives passed in.

    :param archives: The archives, in the order to apply them.
    :param names: What to call the archives in messages (usually their file names).
    :param archive_type: The type of the result (defaults to that of the first).
    :param chain: Whether to keep every updater.
    :param force: Whether to merge updates that do not follow on from each other.
    :return: The combined archive, and warnings about it.
    """
    reports = [inspect(archive, name) for archive, name in zip(archives, names)]
    warnings = []
    for wrong, problem in _sequence(reports):
        if wrong and not force:
            raise ValueError(f"{problem} (merge them anyway with --force)")
        warnings.append(problem)
    with_updater = [report for report in reports if report.has_updater]
    chained, updater_warnings = chain_updaters(reports, chain=chain)
    if not chained:
        warnings += updater_warnings
    result = merge_archives(archives, archive_type=archive_type)
    path = "/".join(UPDATER_PATH)
    if result.header.archive_type == CarArchiveType.INSTALL:
        result.header.note = archives[-1].header.note
        updates = [
            report
            for report in reports
            if report.archive.header.archive_type == CarArchiveType.INSTALL
        ]
        label = _merged_label(updates) if len(updates) == len(reports) else None
        if label is not None and result.root is not None:
            result.root.name = label
    elif with_updater:
        listed = runs_updater(result.root)
        if listed:
            warnings.append(
                f"the merged archive contains the updater program from "
                f"{with_updater[-1].name} ({path}); C64 OS will run it the first "
                "time that a system made from this archive starts up"
            )
        else:
            warnings.append(
                f"the merged archive contains the updater program from "
                f"{with_updater[-1].name} ({path}), but "
                + (
                    f"has no {'/'.join(COMPONENTS_PATH)}"
                    if listed is None
                    else f"its {'/'.join(COMPONENTS_PATH)} does not list it"
                )
                + ", so nothing shows that C64 OS will run it"
            )
    if chained:
        components = chained_components(_components(result.root), chained)
        parent = _find(result.root, COMPONENTS_PATH[:-1])
        assert isinstance(parent, ArchiveDirectory)
        position = [child.name for child in parent].index(components.name)
        del parent[position]
        parent.insert(position, components)
        warnings += updater_warnings
    return result, warnings
