import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import framing  # noqa: E402
import modem  # noqa: E402


def frame_audio(payload):
    return modem.modulate(framing.build_frame(payload))


def silence(n):
    return np.zeros(n, dtype=np.float32)


class TestCRC(unittest.TestCase):
    def test_known_check_value(self):
        # Standard check value for CRC-16/CCITT-FALSE.
        self.assertEqual(framing.crc16_ccitt(b"123456789"), 0x29B1)


class TestFrameLayout(unittest.TestCase):
    def test_frame_length(self):
        bits = framing.build_frame(b"abc")
        self.assertEqual(len(bits), 32 + 16 + 16 + 3 * 8 + 16)

    def test_header(self):
        bits = framing.build_frame(b"")
        self.assertEqual(bits[:48], framing.HEADER_BITS)

    def test_too_long(self):
        with self.assertRaises(ValueError):
            framing.build_frame(b"x" * (framing.MAX_PAYLOAD + 1))


class TestReceive(unittest.TestCase):
    def test_unknown_offset(self):
        audio = np.concatenate([silence(7777), frame_audio(b"hello"),
                                silence(3000)])
        self.assertEqual(list(framing.receive_frames(audio)),
                         [(b"hello", None)])

    def test_noise_and_attenuation(self):
        rng = np.random.default_rng(1)
        audio = np.concatenate([silence(5000), 0.3 * frame_audio(b"quiet"),
                                silence(5000)])
        audio = audio + rng.normal(0, 0.05, len(audio)).astype(np.float32)
        self.assertEqual(list(framing.receive_frames(audio)),
                         [(b"quiet", None)])

    def test_phase_shift(self):
        # Flip the sign of the signal (180 degree shift) and use the
        # 90-degree shifted version: sync must still be found.
        clean = frame_audio(b"phase")
        for audio in (-clean, framing._quadrature(clean).astype(np.float32)):
            audio = np.concatenate([silence(2000), audio, silence(2000)])
            self.assertEqual(list(framing.receive_frames(audio)),
                             [(b"phase", None)])

    def test_two_frames(self):
        audio = np.concatenate([silence(1000), frame_audio(b"one"),
                                silence(4000), frame_audio(b"two"),
                                silence(1000)])
        payloads = [p for p, _ in framing.receive_frames(audio)]
        self.assertEqual(payloads, [b"one", b"two"])

    def test_corruption_detected(self):
        bits = framing.build_frame(b"secret")
        bits[-20] ^= 1          # flip one payload bit
        audio = np.concatenate([silence(1000), modem.modulate(bits),
                                silence(1000)])
        results = list(framing.receive_frames(audio))
        self.assertEqual(len(results), 1)
        self.assertIsNone(results[0][0])
        self.assertIsInstance(results[0][1], framing.FrameError)

    def test_silence_has_no_frames(self):
        rng = np.random.default_rng(2)
        noise = rng.normal(0, 0.1, 44100).astype(np.float32)
        self.assertEqual(list(framing.receive_frames(noise)), [])


if __name__ == "__main__":
    unittest.main()
