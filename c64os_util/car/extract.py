"""
Extracting archives onto a host file system, and the conventions for naming C64 files
there (which are also needed to read such files back into an archive).

Extraction is planned first and carried out second, so that a problem (an existing
file, an unusable name) is reported before anything has been written.
"""

import dataclasses
import enum
import os
import re
import typing
import unicodedata
from pathlib import Path

from ..util import LC_CODEC
from .archive import C64Archive
from .common import CarArchiveType, CarRecordType
from .record import ArchiveDirectory, ArchiveFile, ArchiveRecord

X00_MAGIC = b"C64File\0"
X00_HEADER_SIZE = 26
X00_NAME_SIZE = 16
X00_PATTERN = re.compile(r"^(?P<stem>.+)\.(?P<letter>[PSUR])(?P<number>\d\d)$", re.I)
X00_LETTERS = {CarRecordType.PRGFILE: "P", CarRecordType.SEQFILE: "S"}
SUFFIXES = {CarRecordType.PRGFILE: ",prg", CarRecordType.SEQFILE: ",seq"}
ULTIMATE_EXTENSIONS = {CarRecordType.PRGFILE: ".prg", CarRecordType.SEQFILE: ".seq"}
#: PETSCII codes that are readable, but which FAT file systems do not allow in a name.
ULTIMATE_FORBIDDEN = frozenset(b':/\\*"<>?')
#: A name ending in one of these gets ``{}`` appended, so that the ending is not taken
#: for the file type.
ULTIMATE_TYPE_ENDINGS = (".PRG", ".SEQ", ".USR", ".REL")
ULTIMATE_FILE_PATTERN = re.compile(r"^(?P<stem>.+)\.(?P<type>prg|seq|usr|rel)$", re.I)
ULTIMATE_TOKEN_PATTERN = re.compile(
    r"\{(?P<hex>(?:[0-9A-Fa-f]{2})*)\}|(?P<char>.)", re.S
)


class NameStyle(enum.Enum):
    """
    How extracted files are named on the host.
    """

    #: ``name,prg`` and ``name,seq``; the convention ``car create`` reads back.
    SUFFIX = "suffix"
    #: The bare name. The file type is not recorded.
    PLAIN = "plain"
    #: PC64 ``.P00``/``.S00`` containers, which hold the exact C64 name in a header.
    X00 = "x00"
    #: The names used by the software IEC drive of the Ultimate 64 and Commodore 64
    #: Ultimate: ``NAME.prg``/``NAME.seq``, with other PETSCII codes as ``{XX}`` hex.
    ULTIMATE = "ultimate"


class Existing(enum.Enum):
    """
    What to do when a file to be extracted already exists.
    """

    ERROR = "error"
    FORCE = "force"
    SKIP = "skip"


def fold_name(name: str) -> str:
    """
    Reduce a file name to the form a case-insensitive file system compares.

    :param name: The file name.
    :return: The folded name.
    """
    return unicodedata.normalize("NFC", name).casefold()


def host_name(name: str) -> str:
    """
    Check that a record name can be used as a single file name on the host.

    :param name: The record name.
    :return: The same name.
    :raises: ValueError
    """
    unusable = not name or name in (".", "..")
    if unusable or any(c in "/\\" or ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError(f"record name cannot be used as a file name: {name!r}")
    return name


def ultimate_name(name: str) -> str:
    """
    Convert a record name to the form used by the Ultimate's software IEC drive, which
    maps each C64 name to a distinct name that is valid on a FAT file system.

    PETSCII codes $20-$5F are kept as they are (so unshifted letters appear in upper
    case). Every other code is written as two hex digits in braces, as are characters
    which FAT does not allow and a leading full stop. Adjacent codes share one pair of
    braces: ``NESTester`` becomes ``{CEC5D3D4}ESTER``. A name which itself ends in a
    file type, such as ``hello.prg``, gets an empty pair: ``HELLO.PRG{}``.

    These rules were checked against the firmware of a Commodore 64 Ultimate, by
    having it create files and reading their names back.

    :param name: The record name.
    :return: The host file name (without a file type extension).
    :raises: ValueError
    """
    if not name:
        raise ValueError(f"record name cannot be used as a file name: {name!r}")
    result = ""
    in_braces = False
    for index, code in enumerate(name.encode(LC_CODEC)):
        leading_dot = index == 0 and code == ord(".")
        if 0x20 <= code < 0x60 and code not in ULTIMATE_FORBIDDEN and not leading_dot:
            result += chr(code)
            in_braces = False
        else:
            result = (result[:-1] if in_braces else result + "{") + f"{code:02X}}}"
            in_braces = True
    if result.endswith(ULTIMATE_TYPE_ENDINGS):
        result += "{}"
    return result


def parse_ultimate_name(host: str) -> str:
    """
    Convert a name in the form used by the Ultimate's software IEC drive back to a
    record name. This is the reverse of :func:`ultimate_name`, and reads names the way
    the Ultimate's firmware does: letters are unshifted whatever their case.

    :param host: The host name, without a file type extension.
    :return: The record name.
    :raises: ValueError
    """
    codes = bytearray()
    for token in ULTIMATE_TOKEN_PATTERN.finditer(host):
        if token["char"] is None:
            codes += bytes.fromhex(token["hex"])
            continue
        code = ord(token["char"].upper())
        if not 0x20 <= code < 0x60:
            raise ValueError(f"not a name in the Ultimate's format: {host!r}")
        codes.append(code)
    try:
        return codes.decode(LC_CODEC)
    except UnicodeDecodeError as error:
        raise ValueError(f"not a name in the Ultimate's format: {host!r}") from error


def parse_ultimate_file_name(
    host: str,
) -> typing.Tuple[str, typing.Optional[CarRecordType]]:
    """
    Convert the name of a file as stored by the Ultimate's software IEC drive back to
    a record name and file type.

    :param host: The host file name.
    :return: The record name, and the file type (None if the name has no extension).
    :raises: ValueError
    """
    match = ULTIMATE_FILE_PATTERN.match(host)
    if match is None:
        return parse_ultimate_name(host), None
    types = {ending: file_type for file_type, ending in ULTIMATE_EXTENSIONS.items()}
    file_type = types.get("." + match["type"].lower())
    if file_type is None:
        raise ValueError(f"archives cannot hold files of this type: {host!r}")
    return parse_ultimate_name(match["stem"]), file_type


def parse_x00(
    host: str, data: bytes
) -> typing.Optional[typing.Tuple[str, CarRecordType, bytes]]:
    """
    Read a PC64 (``.P00``/``.S00``) container.

    :param host: The host file name.
    :param data: The contents of the host file.
    :return: The record name, file type and file contents; or None if this is not a
        PC64 container.
    :raises: ValueError
    """
    match = X00_PATTERN.match(host)
    if match is None or len(data) < X00_HEADER_SIZE or not data.startswith(X00_MAGIC):
        return None
    types = {letter: file_type for file_type, letter in X00_LETTERS.items()}
    file_type = types.get(match["letter"].upper())
    if file_type is None:
        raise ValueError(f"archives cannot hold files of this type: {host!r}")
    name_bytes = data[len(X00_MAGIC) :][:X00_NAME_SIZE].split(b"\0", 1)[0]
    try:
        name = name_bytes.decode(LC_CODEC)
    except UnicodeDecodeError as error:
        raise ValueError(f"unreadable C64 name inside {host!r}") from error
    return name, file_type, data[X00_HEADER_SIZE:]


def x00_header(name: str) -> bytes:
    """
    Build the 26-byte header of a PC64 (``.P00``/``.S00``) container.

    :param name: The record name.
    :return: The header.
    """
    name_bytes = name.encode(LC_CODEC)
    # magic, the name padded to 16 bytes plus a terminator, REL record size
    return X00_MAGIC + name_bytes.ljust(X00_NAME_SIZE + 1, b"\0") + b"\0"


def case_collisions(
    directory: ArchiveDirectory, path: str = ""
) -> typing.List[typing.Tuple[str, typing.List[str]]]:
    """
    Find records which share a directory and whose names differ only by case. On a
    case-insensitive file system these cannot be extracted side by side.

    :param directory: The directory to search (recursively).
    :param path: The path of that directory, for reporting.
    :return: A list of (directory path, [names]) tuples.
    """
    path = path or directory.name
    found = []
    groups: typing.Dict[str, typing.List[str]] = {}
    for child in directory:
        names = groups.setdefault(fold_name(child.name), [])
        if child.name not in names:
            names.append(child.name)
    for names in groups.values():
        if len(names) > 1:
            found.append((path, names))
    for child in directory.directories():
        found += case_collisions(child, f"{path}/{child.name}")
    return found


@dataclasses.dataclass
class _X00Entry:
    path: Path
    stem: str
    letter: str
    number: int
    name: bytes


class Extractor:  # pylint: disable=R0902
    """
    Plans and performs the extraction of one or more archives into a directory.

    Call :meth:`add` for each archive, in order; later archives replace the files of
    earlier ones. Nothing is written until :meth:`run`. Problems that do not stop the
    extraction are collected in :attr:`warnings`.
    """

    def __init__(  # pylint: disable=R0913
        self,
        output: typing.Union[str, os.PathLike],
        names: NameStyle = NameStyle.SUFFIX,
        existing: Existing = Existing.ERROR,
        scratch: bool = False,
        system: str = "os",
        file_types: typing.Iterable[CarRecordType] = (
            CarRecordType.PRGFILE,
            CarRecordType.SEQFILE,
        ),
        empty_dirs: bool = True,
    ):
        """
        Create a new extractor.

        :param output: The directory to extract into.
        :param names: How extracted files are named.
        :param existing: What to do about files that already exist.
        :param scratch: Delete the files that an archive marks for scratching.
        :param system: The directory (within ``output``) that the contents of INSTALL
            archives go into. Their root record is only a label.
        :param file_types: The file types to extract.
        :param empty_dirs: Create directories even if nothing is extracted into them.
        """
        self.output = Path(output)
        self.names = names
        self.existing = existing
        self.scratch = scratch
        self.system = self._host_name(system)
        self.file_types = tuple(file_types)
        self.empty_dirs = empty_dirs
        self.warnings: typing.List[str] = []
        self.operations: typing.List[tuple] = []
        self._present: typing.Dict[Path, bool] = {}
        self._ours: typing.Set[Path] = set()
        self._seen: typing.Dict[Path, typing.Dict[str, str]] = {}
        self._x00: typing.Dict[Path, typing.List[_X00Entry]] = {}
        self._unscratched: typing.List[str] = []

    def add(self, archive: C64Archive):
        """
        Plan the extraction of an archive.

        :param archive: The archive.
        :raises: ValueError
        """
        root = archive.root
        if root is None:
            return
        if archive.header.archive_type == CarArchiveType.INSTALL:
            base = self.output / self.system
            self._directory(base)
            for child in root if isinstance(root, ArchiveDirectory) else [root]:
                self._record(child, base)
        else:
            self._record(root, self.output)
        if self._unscratched:
            names = ", ".join(self._unscratched)
            self._warn(
                f"{len(self._unscratched)} file(s) marked for scratching were left "
                f"in place (use --scratch to delete them): {names}"
            )
            self._unscratched = []

    def place(self, record: ArchiveRecord, *directories: str):
        """
        Plan the extraction of a single record, on top of what is planned already.

        :param record: The record.
        :param directories: The record names of the directories (within the output
            directory) to put it in, outermost first.
        :raises: ValueError
        """
        parent = self.output
        for directory in directories:
            parent = parent / self._host_name(directory)
            self._directory(parent)
        self._record(record, parent)

    def run(self, log: typing.Optional[typing.Callable[[str], None]] = None):
        """
        Carry out the planned extraction.

        :param log: If provided, called with a description of each step.
        """
        self.output.mkdir(parents=True, exist_ok=True)
        for operation, path, *data in self.operations:
            if log is not None:
                log(f"{operation} {self._relative(path)}")
            if operation == "mkdir":
                path.mkdir(parents=True, exist_ok=True)
            elif operation == "remove":
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data[0])
        self.operations = []

    def _relative(self, path: Path) -> str:
        return path.relative_to(self.output).as_posix()

    def _warn(self, message: str):
        if message not in self.warnings:
            self.warnings.append(message)

    def _exists(self, path: Path) -> bool:
        return self._present.get(path, os.path.lexists(path))

    def _write(self, path: Path, data: bytes):
        self.operations.append(("write", path, data))
        self._present[path] = True
        self._ours.add(path)

    def _remove(self, path: Path):
        self.operations.append(("remove", path))
        self._present[path] = False
        self._ours.discard(path)

    def _directory(self, path: Path):
        """
        Plan a directory, refusing to go through anything that is not a directory.
        """
        if os.path.lexists(path) and (path.is_symlink() or not path.is_dir()):
            raise ValueError(f"{path} exists and is not a directory")
        if self.empty_dirs and not self._present.get(path, False):
            self.operations.append(("mkdir", path))
            self._present[path] = True

    def _may_replace(self, paths: typing.Iterable[Path]) -> bool:
        """
        Decide whether a file can be written, given the paths it would replace.

        :return: False if the file should be skipped.
        :raises: ValueError
        """
        for path in paths:
            if not self._exists(path) or path in self._ours:
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"{path} exists and is not a regular file")
            if self.existing == Existing.ERROR:
                raise ValueError(
                    f"{path} already exists (use --force to overwrite, "
                    "or --skip to keep it)"
                )
            if self.existing == Existing.SKIP:
                return False
        return True

    def _note_name(self, parent: Path, host: str, record: ArchiveRecord):
        """
        Warn if a different record has already claimed this host name, ignoring case.
        """
        seen = self._seen.setdefault(parent, {})
        other = seen.setdefault(fold_name(host), record.name)
        if other == record.name:
            return
        where = self._relative(parent) if parent != self.output else "."
        outcome = (
            "their contents end up in one directory"
            if isinstance(record, ArchiveDirectory)
            else "only the last one extracted survives (--wrap or --ultimate "
            "keeps both)"
        )
        self._warn(
            f"{where}: {other!r} and {record.name!r} differ only by case; on a "
            f"case-insensitive file system (the default on macOS and Windows) {outcome}"
        )

    def _host_name(self, name: str) -> str:
        """
        Get the host name for a record name, without any file type.
        """
        if self.names == NameStyle.ULTIMATE:
            return ultimate_name(name)
        return host_name(name)

    def _file_names(self, name: str) -> typing.Dict[CarRecordType, str]:
        """
        Get the host file name a record name has for each file type.
        """
        host = self._host_name(name)
        endings = {NameStyle.SUFFIX: SUFFIXES, NameStyle.ULTIMATE: ULTIMATE_EXTENSIONS}
        return {
            file_type: host + endings.get(self.names, {}).get(file_type, "")
            for file_type in SUFFIXES
        }

    def _record(self, record: ArchiveRecord, parent: Path):
        name = self._host_name(record.name)
        if isinstance(record, ArchiveDirectory):
            self._note_name(parent, name, record)
            self._directory(parent / name)
            for child in record:
                self._record(child, parent / name)
        elif not isinstance(record, ArchiveFile):
            raise ValueError(f"cannot extract record: {record.name!r}")
        elif record.file_type == CarRecordType.SCRATCH:
            self._scratch(record, parent)
        elif record.file_type in self.file_types:
            if self.names == NameStyle.X00:
                self._x00_file(record, parent)
            else:
                self._file(record, parent)

    def _file(self, record: ArchiveFile, parent: Path):
        hosts = self._file_names(record.name)
        host = hosts[record.file_type]
        self._note_name(parent, host, record)
        path = parent / host
        # the same file with the other file type is an older version of this one
        stale = [parent / other for other in hosts.values() if other != host]
        stale = [other for other in stale if self._exists(other)]
        if not self._may_replace([path] + stale):
            return
        for other in stale:
            self._remove(other)
        self._write(path, record.getvalue())

    def _scratch(self, record: ArchiveFile, parent: Path):
        name = record.name
        if not self.scratch:
            self._unscratched.append(self._relative(parent / self._host_name(name)))
            return
        if self.names == NameStyle.X00:
            entries = self._x00_entries(parent)
            name_bytes = name.encode(LC_CODEC)
            for entry in [e for e in entries if e.name == name_bytes]:
                entries.remove(entry)
                self._remove(entry.path)
            return
        hosts = dict.fromkeys(self._file_names(name).values())
        for path in (parent / host for host in hosts):
            if not self._exists(path):
                continue
            if path not in self._ours and (path.is_symlink() or not path.is_file()):
                raise ValueError(f"{path} exists and is not a regular file")
            self._remove(path)

    def _x00_entries(self, directory: Path) -> typing.List[_X00Entry]:
        """
        Get the PC64 containers in a directory, as it will be once the operations
        planned so far have run.
        """
        if directory in self._x00:
            return self._x00[directory]
        entries = self._x00.setdefault(directory, [])
        if not directory.is_dir():
            return entries
        for path in sorted(directory.iterdir()):
            match = X00_PATTERN.match(path.name)
            if match is None or path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as source:
                header = source.read(X00_HEADER_SIZE)
            if len(header) < X00_HEADER_SIZE or not header.startswith(X00_MAGIC):
                continue
            name = header[len(X00_MAGIC) :][:X00_NAME_SIZE].split(b"\0", 1)[0]
            entries.append(
                _X00Entry(
                    path=path,
                    stem=fold_name(match["stem"]),
                    letter=match["letter"].upper(),
                    number=int(match["number"]),
                    name=name,
                )
            )
        return entries

    def _x00_file(self, record: ArchiveFile, parent: Path):
        host_name(record.name)
        entries = self._x00_entries(parent)
        name_bytes = record.name.encode(LC_CODEC)
        # a container holding this exact C64 name is an older version of this file
        same = [entry for entry in entries if entry.name == name_bytes]
        if not self._may_replace([entry.path for entry in same]):
            return
        for entry in same:
            entries.remove(entry)
            self._remove(entry.path)
        # names that differ only by case share a stem, and are told apart by number
        stem = fold_name(record.name)
        letter = X00_LETTERS[record.file_type]
        used = {e.number for e in entries if (e.stem, e.letter) == (stem, letter)}
        number = next((n for n in range(100) if n not in used), None)
        if number is None:
            raise ValueError(f"too many files named like {record.name!r} in {parent}")
        path = parent / f"{record.name}.{letter}{number:02d}"
        if not self._may_replace([path]):
            return
        entries.append(_X00Entry(path, stem, letter, number, name_bytes))
        self._write(path, x00_header(record.name) + record.getvalue())
