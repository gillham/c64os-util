``car``: an archiving utility
=============================

Creating and Listing Archives
-----------------------------

The ``create`` (``c``), ``list`` (``l``), ``extract`` (``e``) and ``check`` commands
are implemented. The other subcommands are currently placeholders. After installing the project, use
``car`` (or ``poetry run car``). From an uninstalled source checkout, use
``python3 -m scripts.car`` from the project root instead.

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
basename or full path. Quote the pattern to prevent shell expansion. Excluded
directories are not traversed. ``--no-empty-dir`` omits directories left empty
after filtering. ``--sort`` sorts inputs and directory entries by name.

Without ``-o``, ``create`` writes binary CAR data to stdout, suitable for shell
redirection. With ``-o``, it replaces the output only after serialization and
writing succeed. An existing output file inside an input directory is excluded
automatically. The output cannot be an explicitly supplied input file.
``--remove-files`` deletes included source files only after successful output;
excluded files and source directories are retained. If filtering leaves no root
record, creation fails without replacing an existing archive.

Listing
~~~~~~~

``list`` displays the archive type, CAR format version, creation time, optional note,
and each record's type, size, and path. The creation time is shown as stored in the
archive, which has no time zone; ``create`` stores UTC.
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

C64 names are case sensitive, but the file systems of macOS and Windows usually are
not. If two records in a directory differ only by case, ``extract`` warns that one
will overwrite the other; ``--wrap`` and ``--ultimate`` keep both.

The root record of an INSTALL archive is a label, not a directory, so its contents are
extracted into the system directory (``os``; change it with ``--system``). Version 3
archives can mark files for scratching. These are left alone, with a warning, unless
``--scratch`` is given. Symbolic links in the destination are never written through.

Checking C64 OS archives
~~~~~~~~~~~~~~~~~~~~~~~~

The archive format does not care what an archive contains, but C64 OS does. ``check``
reports what it would make of each archive, and warns about contents that treating
the archive as plain files would not account for::

   car check restore.car 1.01.update.car 1.02.update.car

For each archive it shows the header, the update label and versions (the root record
of an update reads like ``k 1.07  <- 1.06``), and notes files marked for scratching and
a replaced Installer. It warns about:

* an updater program (``temporary/updater``), which C64 OS runs when it installs the
  update. Extracting or merging the archive does not do what the updater does, so a
  system built from the files alone lacks its changes. The text embedded in the
  updater is shown, since it names the files the updater touches.
* names that differ only by case.
* an update whose label disagrees with its ``settings/version.t``.

Given several archives, it also checks that each update applies to the version the
ones before it leave behind. ``extract`` repeats the updater warning.

Reference
---------

.. argparse::
   :module: c64os_util.cli
   :func: car_parser
   :prog: car
