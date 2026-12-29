"""
Definitions related to the car CLI script.
"""

import argparse
import os
import sys

from ..car import CarArchiveType, CarRecordType


def _input_filter_arguments(subparser):
    subparser.add_argument(
        "--exclude",
        type=str,
        action="append",
        default=[],
        help="exclude files matching the provided glob-style wildcard pattern "
        "(can be given more than once)",
    )
    subparser.add_argument(
        "--keep-host-files",
        action="store_true",
        help="also archive the files that file managers leave behind, which are "
        "skipped otherwise (.DS_Store, ._*, Thumbs.db, desktop.ini)",
    )
    subparser.add_argument(
        "--scratch",
        type=str,
        action="append",
        default=[],
        metavar="PATH",
        help="add a record that marks a file for scratching (deleting) when the "
        "archive is installed; the path is relative to the archive's root, with / "
        "between directories (can be given more than once)",
    )


def _create_parser(subparsers):
    subparser = subparsers.add_parser(
        "create", aliases=["c"], help="create a new archive"
    )
    subparser.add_argument(
        "file",
        type=str,
        nargs="+",
        help="input paths; ,prg/,seq suffixes set type and are stripped from names",
    )
    subparser.add_argument(
        "-o",
        "--output",
        type=str,
        help="write output to specified file (instead of stdout)",
    )
    subparser.add_argument(
        "-t",
        "--type",
        type=str,
        choices=[t.name.lower() for t in CarArchiveType],
        help="set the archive type (default: general)",
    )
    subparser.add_argument("--note", type=str, help="set the archive note field")
    subparser.add_argument(
        "--root-name", type=str, help="override the top-level file or directory name"
    )
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "--wrap",
        action="store_true",
        help="read PC64 .P00/.S00 containers (as written by extract --wrap), taking "
        "each file's name and type from its container",
    )
    group.add_argument(
        "--ultimate",
        action="store_true",
        help="read names as the Ultimate 64 / Commodore 64 Ultimate software IEC "
        "drive stores them (as written by extract --ultimate)",
    )
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "-s",
        "--seq",
        dest="file_type",
        action="store_const",
        const=CarRecordType.SEQFILE,
        help="default to SEQ for files without a ,prg/,seq suffix (default)",
    )
    group.add_argument(
        "-p",
        "--prg",
        dest="file_type",
        action="store_const",
        const=CarRecordType.PRGFILE,
        help="default to PRG for files without a ,prg/,seq suffix",
    )
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "--recursive",
        action="store_true",
        help="add directory contents recursively (default)",
    )
    group.add_argument(
        "--no-recursive",
        dest="recursive",
        action="store_false",
        help="do not add directory contents recursively",
    )
    subparser.add_argument(
        "--no-empty-dir", action="store_true", help="do not add empty directories"
    )
    subparser.add_argument(
        "--remove-files",
        action="store_true",
        help="remove files from disk after adding them to the archive",
    )
    _input_filter_arguments(subparser)
    subparser.add_argument(
        "--sort",
        action="store_true",
        help="when creating an archive, sort directory "
        "and file entries according to their name",
    )
    subparser.set_defaults(
        subcmd="create",
        type="general",
        note="",
        file_type=CarRecordType.SEQFILE,
        recursive=True,
        output=sys.stdout.buffer,
    )


def _append_parser(subparsers):
    subparser = subparsers.add_parser(
        "append", aliases=["a"], help="append files to the end of an archive"
    )
    subparser.add_argument("archive", type=str, help="path to archive file")
    subparser.add_argument(
        "file",
        type=str,
        nargs="+",
        help="input paths; ,prg/,seq suffixes set type and are stripped from names",
    )
    subparser.add_argument(
        "-b",
        "--base",
        type=str,
        default="",
        help="directory within the archive to add to, as a path that starts with "
        "the archive's root (defaults to the root)",
    )
    subparser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="replace files that the archive already contains (instead of failing)",
    )
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "-o",
        "--output",
        type=str,
        help="write output to specified file (instead of stdout)",
    )
    group.add_argument(
        "-i",
        "--in-place",
        action="store_true",
        help="operate directly on the input file (instead of generating a new output)",
    )
    subparser.add_argument(
        "-t",
        "--type",
        type=str,
        choices=[t.name.lower() for t in CarArchiveType],
        help="change the archive type",
    )
    subparser.add_argument("--note", type=str, help="change the archive note field")
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "--wrap",
        action="store_true",
        help="read PC64 .P00/.S00 containers (as written by extract --wrap), taking "
        "each file's name and type from its container",
    )
    group.add_argument(
        "--ultimate",
        action="store_true",
        help="read names as the Ultimate 64 / Commodore 64 Ultimate software IEC "
        "drive stores them (as written by extract --ultimate)",
    )
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "-s",
        "--seq",
        dest="file_type",
        action="store_const",
        const=CarRecordType.SEQFILE,
        help="default to SEQ for files without a ,prg/,seq suffix (default)",
    )
    group.add_argument(
        "-p",
        "--prg",
        dest="file_type",
        action="store_const",
        const=CarRecordType.PRGFILE,
        help="default to PRG for files without a ,prg/,seq suffix",
    )
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "--recursive",
        action="store_true",
        help="add directory contents recursively (default)",
    )
    group.add_argument(
        "--no-recursive",
        dest="recursive",
        action="store_false",
        help="do not add directory contents recursively",
    )
    subparser.add_argument(
        "--no-empty-dir", action="store_true", help="do not add empty directories"
    )
    subparser.add_argument(
        "--remove-files",
        action="store_true",
        help="remove files from disk after adding them to the archive",
    )
    _input_filter_arguments(subparser)
    subparser.add_argument(
        "--sort",
        action="store_true",
        help="after appending, re-sort directory and "
        "file entries according to their name",
    )
    subparser.set_defaults(
        subcmd="append",
        file_type=CarRecordType.SEQFILE,
        recursive=True,
        output=sys.stdout.buffer,
    )


def _extract_parser(subparsers):
    subparser = subparsers.add_parser(
        "extract", aliases=["e"], help="extract files from an archive"
    )
    subparser.add_argument("archive", type=str, nargs="+", help="path to archive file")
    subparser.add_argument(
        "-o",
        "--output",
        type=str,
        help="create files in the specified directory (instead of current directory)",
    )
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "--no-seq", action="store_true", help="do not extract files of type SEQ"
    )
    group.add_argument(
        "--no-prg", action="store_true", help="do not extract files of type PRG"
    )
    subparser.add_argument(
        "--no-empty-dir", action="store_true", help="do not create empty directories"
    )
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "-f", "--force", action="store_true", help="silently overwrite existing files"
    )
    group.add_argument(
        "-k", "--skip", action="store_true", help="silently skip over existing files"
    )
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "--wrap",
        action="store_true",
        help="wrap files in PC64 .P00/.S00 containers, which keep the exact C64 "
        "name (so names differing only by case do not overwrite each other)",
    )
    group.add_argument(
        "--plain",
        action="store_true",
        help="use bare file names, without the ,prg/,seq suffix (file types are lost)",
    )
    group.add_argument(
        "--ultimate",
        action="store_true",
        help="use the names of the Ultimate 64 / Commodore 64 Ultimate software IEC "
        "drive: NAME.prg and NAME.seq, with shifted and special characters written "
        "as {XX} hex codes (also for SD2IEC firmware that uses the same format)",
    )
    subparser.add_argument(
        "--scratch",
        action="store_true",
        help="delete the files that an archive marks for scratching",
    )
    subparser.add_argument(
        "--system",
        type=str,
        default="os",
        help="directory that the contents of install archives go into (default: os)",
    )
    subparser.add_argument(
        "--chain-updaters",
        action="store_true",
        help="when extracting several C64 OS updates, keep the updater program of "
        "each (instead of only the last) and list them all in "
        "settings/components.t, so that C64 OS runs each of them when it next "
        "starts up",
    )
    subparser.add_argument(
        "--boot-ultimate",
        action="store_true",
        help="make an extracted C64 OS system ready to start up from the software "
        "IEC drive of an Ultimate 64 / Commodore 64 Ultimate: put the c64os and "
        "c64os setup programs (from the system's c64tools) beside the system "
        "directory, and enable the u64iec.r driver in settings/components.t; "
        "usually given along with --ultimate",
    )
    subparser.add_argument(
        "--verbose", action="store_true", help="print each step as it is carried out"
    )
    subparser.set_defaults(subcmd="extract", output=os.getcwd())


def _check_parser(subparsers):
    subparser = subparsers.add_parser(
        "check",
        help="report what C64 OS would make of archives, and warn about contents "
        "(such as updater programs) that plain extraction does not account for",
    )
    subparser.add_argument(
        "archive",
        type=str,
        nargs="+",
        help="path to archive file; give a restore archive and its updates in "
        "order to check that they follow on from each other",
    )
    subparser.add_argument(
        "--strict",
        action="store_true",
        help="exit with an error if there is anything to warn about",
    )
    subparser.set_defaults(subcmd="check")


def _merge_parser(subparsers):
    subparser = subparsers.add_parser(
        "merge", aliases=["m"], help="merge multiple archives into one"
    )
    subparser.add_argument(
        "archive",
        type=str,
        nargs="+",
        help="path to archive file; later archives are applied over earlier ones, "
        "so give a restore archive and its updates (or a series of updates) in order",
    )
    subparser.add_argument(
        "-o",
        "--output",
        type=str,
        help="write output to specified file (instead of stdout)",
    )
    subparser.add_argument(
        "-t",
        "--type",
        type=str,
        choices=[t.name.lower() for t in CarArchiveType],
        help="set the archive type (default: that of the first archive)",
    )
    subparser.add_argument("--note", type=str, help="change the archive note field")
    subparser.add_argument(
        "--root-name",
        type=str,
        help="override the name of the root record (for an update, its label)",
    )
    subparser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="merge C64 OS updates even if they do not follow on from each other",
    )
    subparser.add_argument(
        "--chain-updaters",
        action="store_true",
        help="keep the updater program of every C64 OS update (instead of only the "
        "last) and list them all in settings/components.t, so that C64 OS runs "
        "each of them when it next starts up",
    )
    subparser.add_argument(
        "--sort",
        action="store_true",
        help="after concatenating, re-sort directory and "
        "file entries according to their name",
    )
    subparser.set_defaults(subcmd="merge", output=sys.stdout.buffer)


def _list_parser(subparsers):
    subparser = subparsers.add_parser(
        "list", aliases=["l"], help="list the files and directories within an archive"
    )
    subparser.add_argument("archive", type=str, help="path to archive file")
    subparser.add_argument(
        "base",
        type=str,
        nargs="?",
        default="",
        help="base starting path within the archive (defaults to root)",
    )
    subparser.add_argument(
        "-n",
        "--depth",
        type=int,
        default=-1,
        help="levels below the starting record (0: start only; -1: unlimited)",
    )
    subparser.set_defaults(subcmd="list")


def _info_parser(subparsers):
    subparser = subparsers.add_parser(
        "info", aliases=["i"], help="read or write metadata on an archive"
    )
    subparser.add_argument("archive", type=str, help="path to archive file")
    subparser.add_argument(
        "field",
        type=str,
        nargs="?",
        default=None,
        choices=["type", "version", "timestamp", "note"],
        help="field to read from or write to (omit to read them all)",
    )
    subparser.add_argument(
        "value",
        type=str,
        nargs="?",
        default=None,
        help="new value to write, changing the archive in place (omit for read); "
        "a timestamp is written as YYYY-MM-DD HH:MM, or now",
    )
    subparser.set_defaults(subcmd="info")


def car_parser():
    """
    Build and return an argparse parser for car operations.

    :return: An argparse parser object (pre-populated).
    """
    parser = argparse.ArgumentParser(
        description="an archiving utility for C64 OS",
        epilog="run '%(prog)s <subcommand> -h' for more information",
    )
    parser._optionals.title = "global options"  # pylint: disable=W0212
    subparsers = parser.add_subparsers(title="subcommands", metavar="")
    _create_parser(subparsers)
    _append_parser(subparsers)
    _extract_parser(subparsers)
    _merge_parser(subparsers)
    _list_parser(subparsers)
    _info_parser(subparsers)
    _check_parser(subparsers)
    return parser
