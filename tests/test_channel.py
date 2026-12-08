"""Tests against a simulated room (echo, frequency tilt, quiet, noisy)."""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import channel  # noqa: E402
import framing  # noqa: E402
import modem  # noqa: E402

MSG = b"hello over the air"


def bit_errors(received, baud, guard):
    sent = framing.build_frame(MSG)
    corr = framing.correlate_sync(received, framing.sync_template(baud=baud))
    got = modem.demodulate(received, int(corr.argmax()), len(sent),
                           baud=baud, guard=guard)
    return sum(a != b for a, b in zip(sent, got))


class TestChannel(unittest.TestCase):
    def test_impulse_response_echo_level(self):
        ir = channel.room_impulse_response(decay_ms=30, echo_level=0.4)
        self.assertEqual(ir[0], 1.0)
        self.assertAlmostEqual(np.sum(ir[1:] ** 2), 0.4, places=6)

    def test_tilt_makes_2200_quieter(self):
        t = np.arange(44100) / 44100
        lo = channel.lowpass(np.sin(2 * np.pi * 1200 * t), 1000)
        hi = channel.lowpass(np.sin(2 * np.pi * 2200 * t), 1000)
        self.assertGreater(np.abs(lo[4410:]).max(), np.abs(hi[4410:]).max())


class TestEchoRoom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        audio = framing.frame_to_audio(MSG, baud=50)
        # A fairly echoey room: 40 ms reverb carrying half the direct energy.
        cls.rooms = [channel.simulate(audio, decay_ms=40, echo_level=0.5,
                                      seed=s) for s in range(4)]

    def test_guard_reduces_bit_errors(self):
        without = sum(bit_errors(r, 50, 0.0) for r in self.rooms)
        with_guard = sum(bit_errors(r, 50, modem.GUARD) for r in self.rooms)
        self.assertLess(with_guard, without)

    def test_mild_room_decodes(self):
        audio = framing.frame_to_audio(MSG, baud=50)
        for seed in range(3):
            heard = channel.simulate(audio, decay_ms=20, echo_level=0.5,
                                     seed=seed)
            self.assertEqual(framing.receive_frames(heard), [(MSG, None)],
                             f"seed {seed}")


class TestBaud(unittest.TestCase):
    def test_each_baud_round_trips(self):
        for baud in (25, 50, 100):
            audio = framing.frame_to_audio(MSG, baud=baud)
            self.assertEqual(framing.receive_frames(audio, baud=baud),
                             [(MSG, None)], f"{baud} baud")

    def test_mismatched_baud_finds_nothing(self):
        audio = framing.frame_to_audio(MSG, baud=25)
        self.assertEqual(framing.receive_frames(audio, baud=50), [])


if __name__ == "__main__":
    unittest.main()
