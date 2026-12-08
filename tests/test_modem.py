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


class TestDemodulate(unittest.TestCase):
    def test_goertzel_picks_right_tone(self):
        block = modem.modulate([1])
        self.assertGreater(modem.goertzel_power(block, modem.F1),
                           10 * modem.goertzel_power(block, modem.F0))

    def test_vectorized_matches_goertzel(self):
        rng = np.random.default_rng(4)
        spb = modem.samples_per_bit()
        audio = rng.normal(0, 1, 30 * spb).astype(np.float32)
        loop = [1 if modem.goertzel_power(audio[i * spb:(i + 1) * spb], modem.F1)
                > modem.goertzel_power(audio[i * spb:(i + 1) * spb], modem.F0)
                else 0 for i in range(30)]
        self.assertEqual(modem.demodulate(audio), loop)

    def test_clean_round_trip(self):
        data = b"hello world"
        bits = modem.bytes_to_bits(data)
        out = modem.demodulate(modem.modulate(bits))
        self.assertEqual(modem.bits_to_bytes(out), data)

    def test_noisy_round_trip(self):
        rng = np.random.default_rng(0)
        bits = modem.bytes_to_bits(b"noise test")
        audio = modem.modulate(bits)
        noisy = audio + rng.normal(0, 0.3, len(audio)).astype(np.float32)
        self.assertEqual(modem.demodulate(noisy), bits)

    def test_start_offset(self):
        bits = modem.bytes_to_bits(b"ok")
        audio = np.concatenate([np.zeros(1234, np.float32),
                                modem.modulate(bits)])
        self.assertEqual(modem.demodulate(audio, start=1234), bits)

    def test_num_bits_limit(self):
        audio = modem.modulate([1, 0, 1, 1])
        self.assertEqual(modem.demodulate(audio, num_bits=2), [1, 0])


if __name__ == "__main__":
    unittest.main()
