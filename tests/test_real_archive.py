"""
Tests against an official C64 OS update archive.

The archive is not ours to redistribute, so it is downloaded rather than stored in the
repository. These tests are skipped when it cannot be fetched (e.g. offline).
"""

import hashlib
import io
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

from c64os_util.car import C64Archive, CarArchiveType, CarRecordType

URL = (
    "https://s3.amazonaws.com/com.c64os.resources/c64os/software_updates/"
    "1.09.update.car"
)
SHA256 = "1a79a9e4fb5574b8a2ede1e3d488f2c94d196a57e2f49a625eeb057101455f49"


class TestRealArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            with urllib.request.urlopen(URL, timeout=15) as response:
                cls.data = response.read()
        except OSError as error:
            raise unittest.SkipTest(f"cannot download {URL}: {error}")
        digest = hashlib.sha256(cls.data).hexdigest()
        if digest != SHA256:
            raise AssertionError(f"{URL} has changed: SHA-256 is now {digest}")

    def test_deserialize(self):
        archive = C64Archive.deserialize(io.BytesIO(self.data))
        self.assertEqual(archive.header.version, 3)
        self.assertEqual(archive.header.archive_type, CarArchiveType.INSTALL)
        self.assertEqual(archive.header.note, "C64 OS v1.09 Update")
        self.assertEqual(archive.root.name, "n 1.09  <- 1.08")
        self.assertEqual(len(archive.root), 15)
        self.assertEqual(archive.root["booter"].file_type, CarRecordType.PRGFILE)
        self.assertEqual(archive.root["booter"].size, 2957)
        notes = archive.root["docs"]["release notes"]
        self.assertEqual(
            [r.record_type for r in notes if r.name == "rnotes.tpl"],
            [CarRecordType.SCRATCH, CarRecordType.SEQFILE],
        )
        self.assertEqual(notes["rnotes.tpl"].size, 257)

    def test_round_trip(self):
        with io.BytesIO() as buffer:
            C64Archive.deserialize(io.BytesIO(self.data)).serialize(buffer)
            data = buffer.getvalue()
        # Stale bytes after the note's terminator are not kept, so the header's note
        # and the checksum differ. Everything else must be identical.
        self.assertEqual(data[:17], self.data[:17])
        note = b"\xc364 \xcf\xd3 V1.09 \xd5PDATE"
        self.assertEqual(data[17:48], note.ljust(31, b"\0"))
        self.assertEqual(len(data), len(self.data))
        self.assertTrue(data[48:-4] == self.data[48:-4], "records differ")

    def test_list(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "1.09.update.car"
            path.write_bytes(self.data)
            result = subprocess.run(
                [sys.executable, "-m", "c64os_util.cli.car_main", "list", str(path)],
                cwd=Path(__file__).resolve().parents[1],
                capture_output=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(
            lines[:4],
            [
                b"Type: install",
                b"Version: 3",
                b"Created: 2026-07-23 02:36",
                b"Note: C64 OS v1.09 Update",
            ],
        )
        self.assertEqual(len(lines), 171)
        self.assertEqual(sum(line.startswith(b"SCR") for line in lines), 2)
