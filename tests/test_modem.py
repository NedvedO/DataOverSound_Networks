import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import modem  # noqa: E402


class TestBits(unittest.TestCase):
    def test_byte_to_bits_msb_first(self):
        self.assertEqual(modem.bytes_to_bits(b"A"), [0, 1, 0, 0, 0, 0, 0, 1])

    def test_round_trip(self):
        data = "héllo, network 📡".encode("utf-8")
        self.assertEqual(modem.bits_to_bytes(modem.bytes_to_bits(data)), data)


class TestModulate(unittest.TestCase):
    def test_length(self):
        audio = modem.modulate([1, 0, 1])
        self.assertEqual(len(audio), 3 * modem.samples_per_bit())

    def test_tone_frequency(self):
        spb = modem.samples_per_bit()
        for bit, expected in ((1, modem.F1), (0, modem.F0)):
            audio = modem.modulate([bit] * 20)
            spectrum = np.abs(np.fft.rfft(audio))
            freqs = np.fft.rfftfreq(len(audio), 1 / modem.SAMPLE_RATE)
            self.assertAlmostEqual(freqs[spectrum.argmax()], expected,
                                   delta=modem.SAMPLE_RATE / (20 * spb))

    def test_wav_round_trip(self):
        audio = modem.modulate(modem.bytes_to_bits(b"hi"))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.wav")
            modem.write_wav(path, audio)
            back, rate = modem.read_wav(path)
        self.assertEqual(rate, modem.SAMPLE_RATE)
        np.testing.assert_allclose(back, audio, atol=1e-4)


if __name__ == "__main__":
    unittest.main()
