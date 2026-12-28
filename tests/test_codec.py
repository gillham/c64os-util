import unittest

from c64os_util.util import LC_CODEC, UC_CODEC


class TestCodec(unittest.TestCase):
    def test_underscore(self):
        for codec in (LC_CODEC, UC_CODEC):
            with self.subTest(codec=codec):
                self.assertEqual(b"\xa4".decode(codec), "_")
                self.assertEqual("_".encode(codec), b"\xa4")
                self.assertEqual(b"\xe4".decode(codec).encode(codec), b"\xe4")
