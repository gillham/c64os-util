``car``: an archiving utility
=============================

Creating and Listing Archives
-----------------------------

The commands are ``create`` (``c``), ``append`` (``a``), ``extract`` (``e``),
``merge`` (``m``), ``list`` (``l``), ``info`` (``i``) and ``check``. After installing
the project, use ``car`` (or ``poetry run car``). From an uninstalled source checkout, use
``python3 -m c64os_util.cli.car_main`` from the project root instead.

For example, package an application directory as a GENERAL archive::

   car create /path/to/fmradio --type general --sort -o fmradio.car
   car list fmradio.car

New archives use CAR format version 3, including a little-endian CRC32 trailer
covering the complete preceding archive. Reading accepts versions 2 and 3;
version-3 archives with missing or incorrect checksums are rejected.

A single input keeps its own name as the archive root. Multiple input paths are
placed under a directory named ``archive``. Use ``--root-name "FM Radio 5807"`` to
override that top-level name without renaming the source on disk.
Input directories are traversed
recursively by default; ``--no-recursive`` includes only their immediate files.
Symbolic links are rejected rather than followed.

File types and names
~~~~~~~~~~~~~~~~~~~~

Files ending in ``,prg`` or ``,seq`` (case insensitive) are stored as PRG or SEQ,
respectively, without that suffix in the archive. Other files default to SEQ;
``--prg`` changes that fallback to PRG. Explicit filename suffixes override the
fallback. File contents are preserved exactly, including PRG load addresses.

``create`` can also read the other two naming styles that ``extract`` writes, so an
archive can be extracted, changed and rebuilt in any of them:

* ``--wrap`` reads PC64 ``.P00``/``.S00`` containers. The name and type of each file
  come from its container, and the 26-byte header is removed. Files which are not
  containers are read as described above.
* ``--ultimate`` reads the names of the Ultimate 64 / Commodore 64 Ultimate software
  IEC drive, for files and directories alike: ``{C6}ILE {CD}ANAGER`` is stored as
  ``File Manager``, and ``MAIN.O.prg`` as the PRG file ``main.o``. As on the Ultimate
  itself, letters are unshifted whatever their case on the host.

Archive names must fit the library's 16-byte PETSCII name field. Names that are
too long or cannot be encoded are rejected rather than silently truncated.
Duplicate names, including collisions after stripping type suffixes, are errors.

Filtering and output
~~~~~~~~~~~~~~~~~~~~

``--exclude`` accepts a shell-style wildcard pattern matched against each input's
basename or full path, and can be given more than once. Quote the pattern to prevent
shell expansion. Excluded directories are not traversed. The files that file managers
leave behind (``.DS_Store``, ``._*``, ``Thumbs.db``, ``desktop.ini``) are skipped
unless ``--keep-host-files`` is given; other names that start with a dot are
archived, since C64 OS uses some itself. ``--no-empty-dir`` omits directories left empty
after filtering. ``--sort`` sorts inputs and directory entries by name.

Without ``-o``, ``create`` writes binary CAR data to stdout, suitable for shell
redirection. With ``-o``, it replaces the output only after serialization and
writing succeed. An existing output file inside an input directory is excluded
automatically. The output cannot be an explicitly supplied input file.
``--remove-files`` deletes included source files only after successful output;
excluded files and source directories are retained. If filtering leaves no root
record, creation fails without replacing an existing archive.

An update can mark files of the installed system for scratching (deleting).
``--scratch`` adds such a record, and can be given more than once. Its path is relative
to the root of the archive::

   car create update --type install --root-name "x 1.10  <- 1.09" \
      --scratch "docs/old notes.t" -o 1.10.update.car

A scratch record may share its name with a file in the archive; the old file is then
scratched before the new one is installed.

Listing
~~~~~~~

``list`` displays the archive type, CAR format version, creation time, optional note,
and each record's type, size, and path. The creation time is shown as stored in the
archive, which has no time zone; ``create`` stores local time, as C64 OS does.
File sizes are bytes; directory sizes are immediate child counts.
Type ``SCR`` marks a file to be scratched (deleted) when the archive is installed.
An optional base path selects a record within the archive::

   car list fmradio.car fmradio --depth 1

``--depth 0`` lists only the selected record, ``--depth 1`` also lists immediate
children, and the default ``--depth -1`` lists all descendants. Archive paths use
``/`` separators and include the root name.

Extracting
~~~~~~~~~~

``extract`` writes the contents of one or more archives into the current directory,
or the directory given with ``-o``::

   car extract fmradio.car -o build

The whole extraction is checked before anything is written. If a file already exists
the command stops, unless ``--force`` (overwrite) or ``--skip`` (keep) is given.
Archives are extracted in the order given, and later ones replace the files of
earlier ones, so a restore archive and its updates can be layered in one command::

   car extract restore.car 1.01.update.car 1.02.update.car -o system --scratch

By default a file is named after its record with ``,prg`` or ``,seq`` appended, which
is what ``create`` reads back. ``--plain`` uses the bare name, which loses the file
type. ``--wrap`` writes PC64 ``.P00``/``.S00`` containers instead: each holds the exact
C64 name in a 26-byte header, and names that would collide get the next number
(``.P01``).

``--ultimate`` writes the names used by the software IEC drive of the Ultimate 64 and
Commodore 64 Ultimate, so the result can be copied to a USB stick or SD card and read
with the right C64 names: ``NAME.prg`` and ``NAME.seq``, with the name in upper case
and shifted letters and other special characters written as hex codes in braces
(``File Manager`` becomes ``{C6}ILE {CD}ANAGER``). The rules were checked against the
firmware of a Commodore 64 Ultimate. SD2IEC firmware that stores files in the same
format can use the result too.

``--boot-ultimate`` goes a step further for a C64 OS system, and makes the result
ready to start up from that drive. It puts the ``c64os`` and ``c64os setup`` programs,
which the system holds in ``c64tools``, beside the system directory, and enables the
``u64iec.r`` driver, which ``settings/components.t`` lists commented out (C64 OS 1.07
or later). The option is separate from ``--ultimate``, which is only about how files
are named. One command then turns a restore archive into a directory that the drive
can start C64 OS from::

   car extract restore.car --ultimate --boot-ultimate -o /Volumes/USB/C64OS

When several of the archives are C64 OS updates with an updater program, only the last
updater survives, and ``extract`` warns about the ones that are lost.
``--chain-updaters`` keeps them all, exactly as ``merge --chain-updaters`` does (see
`Merging`_), so one command can turn a restore archive and its updates into a system
that is ready to start up and finish updating itself::

   car extract restore.car 1.01.update.car 1.02.update.car -o /Volumes/USB/C64OS \
      --scratch --chain-updaters --ultimate --boot-ultimate

C64 names are case sensitive, but the file systems of macOS and Windows usually are
not. If two records in a directory differ only by case, ``extract`` warns that one
will overwrite the other; ``--wrap`` and ``--ultimate`` keep both.

The root record of an INSTALL archive is a label, not a directory, so its contents are
extracted into the system directory (``os``; change it with ``--system``). Version 3
archives can mark files for scratching. These are left alone, with a warning, unless
``--scratch`` is given. Symbolic links in the destination are never written through.

Appending
~~~~~~~~~

``append`` adds files and directories to an archive whose root is a directory. It
reads them as ``create`` does, with the same options for names, types and filtering::

   car append fmradio.car help icon.charset,seq -o fmradio2.car
   car append -i fmradio.car topic,seq --base fmradio/help

The result goes to standard output, to the file given with ``-o``, or back into the
archive itself with ``-i``. New records go at the end of the root directory, or of the
directory named with ``--base`` (a path that starts with the root name, as ``list``
shows it). A directory that the archive already has is merged with the one added. A
file that it already has is an error, unless ``--force`` is given to replace it. The
creation time is kept, as are the type and note unless ``--type`` or ``--note``
change them.

Merging
~~~~~~~

``merge`` combines archives into a new one, applying them in the order given, as
installing them one after another would::

   car merge restore.car 1.01.update.car 1.02.update.car -o restore-1.02.car
   car merge 1.07.update.car 1.08.update.car 1.09.update.car -o 1.07-1.09.car

The first archive provides the root directory and, unless ``--type`` is given, the
type of the result. The contents of an INSTALL archive that follows are added to that
root, since its own root record is only a label; any other archive must have a root
of the same name. Files replace earlier files of the same name. Records marked for
scratching are carried out, unless the result is an INSTALL archive itself, which
keeps them. The note is that of the first archive (of the last, for an INSTALL
archive); set it with ``--note``.

Merging C64 OS updates checks that each applies to the version that the ones before
it leave behind, and stops if not (``--force`` merges them regardless). An update made
from updates is labelled to match, such as ``n 1.09  <- 1.06``; ``--root-name`` sets
another label.

Every updater program is ``temporary/updater``, so only the last one survives a
merge, with a warning about the ones that are lost. ``--chain-updaters`` keeps them
all: earlier ones are renamed (``updater-1.07``) and listed in
``settings/components.t`` ahead of the regular updater, so that C64 OS runs each of
them in order the first time it starts up. This needs a ``components.t`` that lists
the updater among the merged files; the 1.07 update provides one.

A chained updater runs with all the merged files in place, where it was written to
run with only those of its own update. Check what it does (``car check`` shows the
drive commands inside it) before relying on the result. Chaining the updaters of
1.07 and 1.09 was tried on a Commodore 64 Ultimate: a restore archive merged from 1.0
through 1.09 started up, both updaters did their work, and C64 OS emptied
``temporary`` afterwards.

A restore archive merged with its updates therefore differs from one that C64 OS
makes of an updated system: in what the updaters do, and in the files that a running
system creates for itself.

Reading and changing the header
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``info`` prints the type, format version, creation time and note of an archive, or
one of them. Given a value as well, it changes that field in the archive itself::

   car info fmradio.car
   car info fmradio.car note
   car info fmradio.car note "FM Radio 5807"
   car info fmradio.car timestamp "2025-02-21 00:55"
   car info fmradio.car version 2

The type is ``general``, ``restore`` or ``install``. A timestamp is written as
``YYYY-MM-DD HH:MM``, or ``now``. The version is 2 or 3; changing it adds or removes
the checksum.

Checking C64 OS archives
~~~~~~~~~~~~~~~~~~~~~~~~

The archive format does not care what an archive contains, but C64 OS does. ``check``
reports what it would make of each archive, and warns about contents that treating
the archive as plain files would not account for::

   car check restore.car 1.01.update.car 1.02.update.car

For each archive it shows the header, the update label and versions (the root record
of an update reads like ``k 1.07  <- 1.06``), and notes files marked for scratching and
a replaced Installer. It warns about:

* an updater program (``temporary/updater``), which C64 OS runs the first time it
  starts up after installing the update (the booter runs it because
  ``settings/components.t`` lists it as ``o/temporary/:updater``). Extracting or
  merging the archive does not do what the updater does, so a system built from the
  files alone lacks its changes until C64 OS has started up from it. The text embedded in the
  updater is shown, since it names the files the updater touches.
* names that differ only by case.
* an update whose label disagrees with its ``settings/version.t``.

Given several archives, it also checks that each update applies to the version the
ones before it leave behind. With ``--strict`` the command fails if it has anything
to warn about, for use in build scripts. ``extract`` repeats the updater warning.

Reference
---------

.. argparse::
   :module: c64os_util.cli
   :func: car_parser
   :prog: car
