``car``: an archiving utility
=============================

Creating and Listing Archives
-----------------------------

The ``create`` (``c``) and ``list`` (``l``) commands are implemented. The other
subcommands are currently placeholders. After installing the project, use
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
fallback. File contents are preserved exactly, including PRG load addresses;
PC64 P00/S00 headers are not automatically unwrapped.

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

Reference
---------

.. argparse::
   :module: c64os_util.cli
   :func: car_parser
   :prog: car
