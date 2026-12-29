"""
The ``car`` command: what each of its subcommands does.
"""

import datetime
import fnmatch
import io
import os
import sys
import tempfile
from importlib import metadata
from pathlib import Path

from .. import c64os
from ..car import (
    ArchiveDirectory,
    ArchiveFile,
    C64Archive,
    CarArchiveType,
    CarRecordType,
)
from ..car.extract import (
    Existing,
    Extractor,
    NameStyle,
    parse_ultimate_file_name,
    parse_ultimate_name,
    parse_x00,
)
from ..car.header import ArchiveTimestamp
from ..car.merge import merge_records, sort_records
from ..car.record.header import ArchiveRecordHeader
from ..util import LC_CODEC
from .car import car_parser

#: Files that the host's file manager leaves behind, which are not archived.
HOST_FILES = [".DS_Store", "._*", "Thumbs.db", "desktop.ini"]


def _record_name(name):
    limit = ArchiveRecordHeader.MAX_NAME_SIZE
    if not name or len(name.encode(LC_CODEC)) > limit:
        raise ValueError(
            f"archive names must contain 1 to {limit} PETSCII bytes: {name!r}"
        )
    return name


def _read_file(path, args):
    """
    Work out the record name, file type and contents that a host file stands for.
    """
    data = path.read_bytes()
    name = path.name
    if args.wrap:
        wrapped = parse_x00(name, data)
        if wrapped is not None:
            return wrapped
    if args.ultimate:
        name, file_type = parse_ultimate_file_name(name)
        return name, file_type or args.file_type, data
    for suffix, file_type in (
        (",prg", CarRecordType.PRGFILE),
        (",seq", CarRecordType.SEQFILE),
    ):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)], file_type, data
    return name, args.file_type, data


def _excluded(path, args):
    patterns = list(args.exclude)
    if not args.keep_host_files:
        patterns += HOST_FILES
    return any(
        fnmatch.fnmatch(path.name, pattern) or fnmatch.fnmatch(path.as_posix(), pattern)
        for pattern in patterns
    )


def _collect_record(path, args, skip, included):
    if path.resolve() in skip or _excluded(path, args):
        return None
    if path.is_symlink():
        raise ValueError(f"symbolic links are not supported: {path}")
    if path.is_dir():
        name = parse_ultimate_name(path.name) if args.ultimate else path.name
        record = ArchiveDirectory(name=_record_name(name))
        children = list(path.iterdir())
        if args.sort:
            children.sort(key=lambda child: child.name)
        for child in children:
            if child.is_dir() and not args.recursive:
                continue
            child_record = _collect_record(child, args, skip, included)
            if child_record is not None:
                record.append(child_record)
        if args.no_empty_dir and not record:
            return None
        return record
    if not path.is_file():
        raise ValueError(f"not a regular file or directory: {path}")
    name, file_type, data = _read_file(path, args)
    record = ArchiveFile(name=_record_name(name), file_type=file_type)
    record.write(data)
    included.append(path)
    return record


def _load(path):
    with open(path, "rb") as source:
        return C64Archive.deserialize(source)


def _write_archive(archive, output):
    """
    Write an archive to a path (replacing a file there only once the whole archive
    is on disk), or to an open binary stream.
    """
    with io.BytesIO() as buffer:
        archive.serialize(buffer)
        payload = buffer.getvalue()
    if not isinstance(output, (str, Path)):
        output.write(payload)
        output.flush()
        return
    output_path = Path(output).resolve()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=output_path.parent, prefix=".car-", delete=False
        ) as destination:
            temporary = Path(destination.name)
            destination.write(payload)
        os.replace(temporary, output_path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _apply_header_options(archive, args):
    if args.type is not None:
        archive.header.archive_type = CarArchiveType[args.type.upper()]
    if args.note is not None:
        archive.header.note = args.note


def _add_scratch_records(root, args):
    """
    Add the records that mark files for scratching (see --scratch).
    """
    for path in args.scratch:
        if not isinstance(root, ArchiveDirectory):
            raise ValueError("an archive of a single file cannot scratch files")
        *parents, name = [_record_name(part) for part in path.split("/")]
        directory = root
        for parent in parents:
            child = directory.get_child(parent)
            if child is None:
                child = ArchiveDirectory(name=parent)
                directory.append(child)
            if not isinstance(child, ArchiveDirectory):
                raise ValueError(f"cannot scratch {path}: {parent} is a file")
            directory = child
        names = [(child.name, child.record_type) for child in directory]
        if (name, CarRecordType.SCRATCH) in names:
            continue
        if isinstance(directory.get_child(name), ArchiveDirectory):
            raise ValueError(f"cannot scratch {path}: it is a directory")
        # the file is scratched before a new one of the same name is installed
        position = len(directory)
        if name in directory:
            position = [child_name for child_name, _ in names].index(name)
        directory.insert(
            position, ArchiveFile(name=name, file_type=CarRecordType.SCRATCH)
        )


def do_create(args):
    """
    Create an archive from files and directories.
    """
    output_path = Path(args.output).resolve() if isinstance(args.output, str) else None
    inputs = [Path(name).absolute() for name in args.file]
    if output_path is not None and output_path in inputs:
        raise ValueError("output must differ from every input file")
    if args.sort:
        inputs.sort(key=lambda path: path.name)
    archive = C64Archive(
        archive_type=CarArchiveType[args.type.upper()],
        note=args.note,
    )
    included = []
    records = []
    for path in inputs:
        record = _collect_record(path, args, {output_path}, included)
        if record is not None:
            records.append(record)
    if not records:
        raise ValueError("no input records remain after filtering")
    if len(inputs) == 1:
        archive.root = records[0]
    else:
        archive.root = ArchiveDirectory(name="archive")
        for record in records:
            archive.root.append(record)
    if args.root_name is not None:
        archive.root.name = _record_name(args.root_name)
    _add_scratch_records(archive.root, args)
    _write_archive(archive, args.output)
    if args.remove_files:
        for path in dict.fromkeys(included):
            path.unlink()


def do_append(args):
    """
    Add files and directories to an existing archive.
    """
    archive = _load(args.archive)
    try:
        target = archive.ls(args.base, sep="/") if args.base else archive.root
    except (ValueError, KeyError) as error:
        raise ValueError(f"path not found in archive: {args.base}") from error
    if not isinstance(target, ArchiveDirectory):
        raise ValueError(
            "files can only be appended to a directory: "
            f"{args.base or 'the archive holds a single file'}"
        )
    output = args.archive if args.in_place else args.output
    # keep the archive itself, and the file being written, out of the archive
    skip = {Path(args.archive).resolve()}
    if isinstance(output, str):
        skip.add(Path(output).resolve())
    inputs = [Path(name).absolute() for name in args.file]
    if args.sort:
        inputs.sort(key=lambda path: path.name)
    included = []
    records = []
    for path in inputs:
        if path.resolve() in skip:
            raise ValueError(f"cannot append the archive to itself: {path}")
        record = _collect_record(path, args, skip, included)
        if record is not None:
            records.append(record)
    if not records:
        raise ValueError("no input records remain after filtering")
    merge_records(target, records, replace=args.force)
    _add_scratch_records(archive.root, args)
    _apply_header_options(archive, args)
    if args.sort:
        sort_records(archive.root)
    _write_archive(archive, output)
    if args.remove_files:
        for path in dict.fromkeys(included):
            path.unlink()


def _warn(message):
    print(f"car: warning: {message}", file=sys.stderr)


def _extractor(args):
    names = NameStyle.SUFFIX
    if args.wrap:
        names = NameStyle.X00
    elif args.plain:
        names = NameStyle.PLAIN
    elif args.ultimate:
        names = NameStyle.ULTIMATE
    existing = Existing.ERROR
    if args.force:
        existing = Existing.FORCE
    elif args.skip:
        existing = Existing.SKIP
    file_types = [CarRecordType.PRGFILE, CarRecordType.SEQFILE]
    if args.no_prg:
        file_types.remove(CarRecordType.PRGFILE)
    if args.no_seq:
        file_types.remove(CarRecordType.SEQFILE)
    return Extractor(
        args.output,
        names=names,
        existing=existing,
        scratch=args.scratch,
        system=args.system,
        file_types=file_types,
        empty_dirs=not args.no_empty_dir,
    )


def do_extract(args):
    """
    Write the contents of archives out as files.
    """
    extractor = _extractor(args)
    sys.stderr.reconfigure(errors="replace")
    sys.stdout.reconfigure(errors="replace")
    archives = [_load(path) for path in args.archive]
    names = [os.path.basename(path) for path in args.archive]
    reports = [c64os.inspect(archive, name) for archive, name in zip(archives, names)]
    # chaining renames updaters, so it comes before the archives are planned
    chained, updater_warnings = c64os.chain_updaters(reports, args.chain_updaters)
    for archive, name, report in zip(archives, names, reports):
        if report.has_updater:
            _warn(
                f"{name} contains an updater program ({'/'.join(c64os.UPDATER_PATH)}), "
                "which C64 OS runs when it starts up after installing this update. "
                "It is extracted as an ordinary file, so the result lacks the "
                f"updater's changes (see: car check {name})."
            )
        extractor.add(archive)
    for warning in updater_warnings:
        _warn(warning)
    components = None
    if chained:
        components = c64os.chained_components(
            c64os.system_components(archives, args.system), chained
        )
    if args.boot_ultimate:
        programs, components = c64os.ultimate_boot_records(
            archives, args.system, components
        )
        for program in programs:
            extractor.place(program)
    if components is not None:
        extractor.place(components, args.system, *c64os.COMPONENTS_PATH[:-1])
    for warning in extractor.warnings:
        _warn(warning)
    extractor.run(log=print if args.verbose else None)


def do_check(args):
    """
    Report what C64 OS would make of archives.
    """
    sys.stdout.reconfigure(errors="replace")
    reports = []
    warnings = 0
    for path in args.archive:
        with open(path, "rb") as source:
            archive = C64Archive.deserialize(source)
        report = c64os.inspect(archive, os.path.basename(path))
        reports.append(report)
        header = archive.header
        print(f"{report.name}:")
        print(f"  Type: {header.archive_type.name.lower()}")
        print(f"  Version: {header.version}")
        print(f"  Created: {header.timestamp.to_datetime():%Y-%m-%d %H:%M}")
        if header.note:
            print(f"  Note: {header.note}")
        if report.label is not None:
            print(f"  Label: {report.label}")
        if report.to_version is not None:
            print(f"  Updates: {report.from_version} to {report.to_version}")
        elif report.system_version is not None:
            print(f"  System version: {report.system_version}")
        print(
            f"  Contents: {report.directories} directories, {report.files} files "
            f"({report.size} bytes)"
        )
        for note in report.notes():
            print(f"  note: {note}")
        for warning in report.warnings():
            print(f"  warning: {warning}")
            warnings += 1
    if len(reports) > 1:
        problems = c64os.check_sequence(reports)
        print("Sequence:")
        for problem in problems:
            print(f"  warning: {problem}")
        if not problems:
            print("  no problems found")
        warnings += len(problems)
    if args.strict and warnings:
        raise ValueError(f"{warnings} warning(s), and --strict was given")


def do_merge(args):
    """
    Combine archives into one.
    """
    archives = [_load(path) for path in args.archive]
    names = [os.path.basename(path) for path in args.archive]
    archive, warnings = c64os.merge(
        archives,
        names,
        archive_type=CarArchiveType[args.type.upper()] if args.type else None,
        chain=args.chain_updaters,
        force=args.force,
    )
    sys.stderr.reconfigure(errors="replace")
    for warning in warnings:
        _warn(warning)
    if args.note is not None:
        archive.header.note = args.note
    if args.root_name is not None:
        archive.root.name = _record_name(args.root_name)
    if args.sort:
        sort_records(archive.root)
    _write_archive(archive, args.output)


def do_list(args):
    """
    List the records of an archive.
    """
    if args.depth < -1:
        raise ValueError("depth must be -1 (unlimited) or nonnegative")
    with open(args.archive, "rb") as source:
        archive = C64Archive.deserialize(source)
    try:
        record = archive.ls(args.base, sep="/") if args.base else archive.root
    except (ValueError, KeyError) as error:
        raise ValueError(f"path not found in archive: {args.base}") from error
    if record is None:
        raise ValueError("archive has no root record")
    # PETSCII names can contain characters the output encoding lacks (e.g. cp1252
    # when redirecting on Windows); print "?" for those instead of failing.
    sys.stdout.reconfigure(errors="replace")
    print(f"Type: {archive.header.archive_type.name.lower()}")
    print(f"Version: {archive.header.version}")
    print(f"Created: {archive.header.timestamp.to_datetime():%Y-%m-%d %H:%M}")
    if archive.header.note:
        print(f"Note: {archive.header.note}")
    _list_record(record, args.base or record.name, args.depth)


def _list_record(record, path, depth):
    kind = "DIR" if isinstance(record, ArchiveDirectory) else record.file_type.name[:3]
    print(f"{kind:3} {record.size:8d} {path}")
    if isinstance(record, ArchiveDirectory) and depth != 0:
        for child in record:
            _list_record(child, f"{path}/{child.name}", depth - 1)


def _parse_timestamp(value):
    if value == "now":
        return datetime.datetime.now()
    try:
        return datetime.datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError(
            f"not a timestamp (use YYYY-MM-DD HH:MM, or now): {value!r}"
        ) from error


def _set_field(header, field, value):
    if field == "type":
        names = [archive_type.name.lower() for archive_type in CarArchiveType]
        if value.lower() not in names:
            raise ValueError(f"type must be one of {', '.join(names)}: {value!r}")
        header.archive_type = CarArchiveType[value.upper()]
    elif field == "note":
        header.note = value
    elif field == "timestamp":
        timestamp = ArchiveTimestamp.from_datetime(_parse_timestamp(value))
        if not 1900 <= timestamp.year <= 2155:
            raise ValueError(f"archives cannot hold the year {timestamp.year}")
        header.timestamp = timestamp
    elif value not in ("2", "3"):
        raise ValueError(f"version must be 2 or 3: {value!r}")
    else:
        header.version = int(value)


def do_info(args):
    """
    Read or change a field of an archive's header.
    """
    archive = _load(args.archive)
    header = archive.header
    if args.value is not None:
        if args.field is None:
            raise ValueError("name the field to change")
        _set_field(header, args.field, args.value)
        # check that the changed header can be written before touching the file
        header.serialize(io.BytesIO())
        _write_archive(archive, args.archive)
        return
    fields = {
        "type": header.archive_type.name.lower(),
        "version": str(header.version),
        "timestamp": f"{header.timestamp.to_datetime():%Y-%m-%d %H:%M}",
        "note": header.note,
    }
    sys.stdout.reconfigure(errors="replace")
    if args.field is not None:
        print(fields[args.field])
        return
    for field, value in fields.items():
        print(f"{field}: {value}")


def main():
    """
    Run the ``car`` command.
    """
    subcmds = {
        "create": do_create,
        "append": do_append,
        "extract": do_extract,
        "merge": do_merge,
        "list": do_list,
        "info": do_info,
        "check": do_check,
    }
    parser = car_parser()
    try:
        version = metadata.version("c64os_util")
    except metadata.PackageNotFoundError:
        version = "0+unknown"
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {version}",
    )
    args = parser.parse_args()
    if not hasattr(args, "subcmd"):
        parser.error("a subcommand is required")
    try:
        subcmd_fn = subcmds[args.subcmd]
        subcmd_fn(args)
    except (
        OSError,
        ValueError,
        KeyError,
        EOFError,
        OverflowError,
    ) as error:
        parser.exit(
            1, f"{parser.prog}: error: {str(error) or 'invalid archive input'}\n"
        )


if __name__ == "__main__":
    main()
