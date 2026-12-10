import random
import unittest

from .. import garc_lib


class TestLazyGarcRoundTrip(unittest.TestCase):
    def setUp(self) -> None:
        rng = random.Random(7)
        self.plain = bytes(rng.randrange(256) for _ in range(300))
        self.repetitive = b"Alola! " * 200
        self.compressed = garc_lib.lz11_dummy_compress(self.repetitive)
        source = garc_lib.GARC(
            version=garc_lib.VER_6, content_pad_to_nearest=4,
            files=[self.plain, self.repetitive, b"tail"],
            raw_files=[self.plain, self.compressed, b"tail"],
        )
        self.garc = garc_lib.GARC.unpack(source.pack())

    def test_lz11_round_trips(self) -> None:
        for data in (b"", b"x", self.plain, self.repetitive):
            self.assertEqual(garc_lib.lz11_decompress(garc_lib.lz11_dummy_compress(data)), data)

    def test_untouched_members_stay_lazy_and_verbatim(self) -> None:
        self.assertEqual(self.garc.raw_files[1], self.compressed)
        files = garc_lib.copy_members(self.garc.files)
        files[2] = b"edited"
        self.assertEqual(self.garc.files[2], b"tail")  # copies never write through
        self.assertTrue(files.is_pristine(1))
        packed = self.garc.pack(files)
        self.garc.verify_packed(packed, files)
        repacked = garc_lib.GARC.unpack(packed)
        self.assertEqual(repacked.raw_files[1], self.compressed)  # not re-encoded
        self.assertEqual(list(repacked.files), [self.plain, self.repetitive, b"edited"])

    def test_verify_packed_rejects_a_mismatch(self) -> None:
        files = garc_lib.copy_members(self.garc.files)
        files[0] = b"changed"
        packed = self.garc.pack(files)
        files[0] = b"something else"
        with self.assertRaises(garc_lib.GARCFormatError):
            self.garc.verify_packed(packed, files)


if __name__ == "__main__":
    unittest.main()
