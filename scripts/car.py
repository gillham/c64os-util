#!/usr/bin/env python3
import datetime
import fnmatch
import io
import os
import sys
import tempfile
from importlib import metadata
from pathlib import Path

from c64os_util.car import (
    ArchiveDirectory,
    ArchiveFile,
    C64Archive,
    CarArchiveType,
    CarRecordType,
)
from c64os_util.car.record.header import ArchiveRecordHeader
from c64os_util.cli import car_parser
from c64os_util.util import LC_CODEC


def _record_name(name):
    limit = ArchiveRecordHeader.MAX_NAME_SIZE
    if not name or len(name.encode(LC_CODEC)) > limit:
        raise ValueError(
            f"archive names must contain 1 to {limit} PETSCII bytes: {name!r}"
        )
    return name


def _collect_record(path, args, output_path, included):
    if output_path is not None and path.resolve() == output_path:
        return None
    if args.exclude and (
        fnmatch.fnmatch(path.name, args.exclude)
        or fnmatch.fnmatch(path.as_posix(), args.exclude)
    ):
        return None
    if path.is_symlink():
        raise ValueError(f"symbolic links are not supported: {path}")
    if path.is_dir():
        record = ArchiveDirectory(name=_record_name(path.name))
        children = list(path.iterdir())
        if args.sort:
            children.sort(key=lambda child: child.name)
        for child in children:
            if child.is_dir() and not args.recursive:
                continue
            child_record = _collect_record(child, args, output_path, included)
            if child_record is not None:
                record.append(child_record)
        if args.no_empty_dir and not record:
            return None
        return record
    if not path.is_file():
        raise ValueError(f"not a regular file or directory: {path}")
    name = path.name
    file_type = args.file_type
    for suffix, record_type in (
        (",prg", CarRecordType.PRGFILE),
        (",seq", CarRecordType.SEQFILE),
    ):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
            file_type = record_type
            break
    record = ArchiveFile(name=_record_name(name), file_type=file_type)
    with path.open("rb") as source:
        record.write(source.read())
    included.append(path)
    return record


def do_create(args):
    output_path = Path(args.output).resolve() if isinstance(args.output, str) else None
    inputs = [Path(name).absolute() for name in args.file]
    if output_path is not None and output_path in inputs:
        raise ValueError("output must differ from every input file")
    if args.sort:
        inputs.sort(key=lambda path: path.name)
    archive = C64Archive(
        archive_type=CarArchiveType[args.type.upper()],
        timestamp=datetime.datetime.now(datetime.timezone.utc),
        note=args.note,
    )
    included = []
    records = []
    for path in inputs:
        record = _collect_record(path, args, output_path, included)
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
    with io.BytesIO() as buffer:
        archive.serialize(buffer)
        payload = buffer.getvalue()
    if output_path is None:
        args.output.write(payload)
        args.output.flush()
    else:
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
    if args.remove_files:
        for path in dict.fromkeys(included):
            path.unlink()


def do_append(args):
    print(args)


def do_extract(args):
    print(args)


def do_merge(args):
    print(args)


def do_list(args):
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


def do_info(args):
    print(args)


def main():
    subcmds = {
        "create": do_create,
        "append": do_append,
        "extract": do_extract,
        "merge": do_merge,
        "list": do_list,
        "info": do_info,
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
        version="%(prog)s {version}".format(version=version),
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
