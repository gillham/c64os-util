import unittest

from c64os_util.util import LC_CODEC, UC_CODEC


class TestCodec(unittest.TestCase):
    def test_underscore(self):
        for codec in (LC_CODEC, UC_CODEC):
            with self.subTest(codec=codec):
                self.assertEqual(b"\xa4".decode(codec), "_")
                self.assertEqual("_".encode(codec), b"\xa4")
                self.assertEqual(b"\xe4".decode(codec).encode(codec), b"\xe4")

    def test_prefers_canonical_codes(self):
        self.assertEqual("C64 Archive".encode(LC_CODEC), b"\xc364 \xc1RCHIVE")
        # printable characters, shifted letters, and the $A0-$BF graphics
        canonical = bytes([*range(0x20, 0x60), *range(0xA0, 0xC0), *range(0xC1, 0xDB)])
        self.assertEqual(canonical.decode(LC_CODEC).encode(LC_CODEC), canonical)
