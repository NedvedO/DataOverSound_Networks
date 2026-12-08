"""A simulated acoustic channel: what the air between speaker and mic does.

Lets the modem be tested against realistic impairments without playing
any sound:

* echo     - a room reflects sound, so each tone keeps ringing for tens of
             milliseconds after it stops (reverberation). Modelled as a
             random impulse response with an exponential decay.
* tilt     - a cheap speaker + laptop mic don't pass all frequencies equally.
             Modelled as a simple low-pass filter, which makes 2200 Hz
             quieter than 1200 Hz (what we measured on a real laptop).
* gain     - the signal arrives much quieter than it was sent.
* noise    - background hiss.
"""

import random
import threading

import numpy as np

import modem


def room_impulse_response(decay_ms=40.0, echo_level=0.3,
                          sample_rate=modem.SAMPLE_RATE, rng=None):
    """Direct sound followed by a decaying tail of random reflections.

    echo_level is the energy of the reflections relative to the direct
    sound (0.3 = the echo carries 30% as much energy as the direct path).
    """
    rng = rng or np.random.default_rng(0)
    n = int(sample_rate * decay_ms * 5 / 1000)     # ~5 time constants long
    t = np.arange(n) / sample_rate
    tail = rng.normal(0, 1, n) * np.exp(-t / (decay_ms / 1000))
    tail[0] = 0
    tail *= np.sqrt(echo_level / np.sum(tail ** 2))
    tail[0] = 1.0                                   # the direct path
    return tail


def lowpass(signal, cutoff_hz, sample_rate=modem.SAMPLE_RATE):
    """One-pole low-pass filter (a gentle high-frequency roll-off)."""
    a = np.exp(-2 * np.pi * cutoff_hz / sample_rate)
    out = np.empty_like(signal)
    y = 0.0
    for i, x in enumerate(signal):
        y = (1 - a) * x + a * y
        out[i] = y
    return out


def simulate(audio, decay_ms=40.0, echo_level=0.3, tilt_hz=1000.0,
             gain=0.05, noise=0.002, seed=0, sample_rate=modem.SAMPLE_RATE):
    """Pass audio through a simulated room. Returns float32 samples."""
    rng = np.random.default_rng(seed)
    x = np.asarray(audio, dtype=np.float64)
    if decay_ms and echo_level:
        ir = room_impulse_response(decay_ms, echo_level, sample_rate, rng)
        x = np.convolve(x, ir)[:len(x)]
    if tilt_hz:
        x = lowpass(x, tilt_hz, sample_rate)
    x = x / (np.abs(x).max() or 1) * gain
    x = x + rng.normal(0, noise, len(x))
    return x.astype(np.float32)


class SimulatedAir:
    """A shared medium at the frame level, for testing the reliable protocol
    quickly without playing sound.

    Every frame a link sends reaches every link (including the sender, the
    way a microphone hears its own speaker) after `delay` seconds, unless it
    is lost. `loss` is the chance a frame is lost; `drop` is an optional
    function (payload -> bool) for deterministic losses in tests.
    """

    def __init__(self, loss=0.0, delay=0.01, seed=0, drop=None):
        self.loss = loss
        self.delay = delay
        self.rng = random.Random(seed)
        self.drop = drop
        self.links = []
        self.lock = threading.Lock()
        self.sent = []          # every payload ever transmitted

    def link(self):
        return SimulatedLink(self)

    def transmit(self, sender, payload):
        with self.lock:
            self.sent.append(payload)
            lost = (self.drop and self.drop(payload)) or \
                self.rng.random() < self.loss
            targets = [] if lost else [l for l in self.links if l.on_frame]
        for link in targets:
            t = threading.Timer(self.delay, link.on_frame, args=(payload,))
            t.daemon = True
            t.start()


class SimulatedLink:
    """Same interface as audio.AudioLink: start(on_frame), send(payload)."""

    def __init__(self, air):
        self.air = air
        self.on_frame = None
        air.links.append(self)

    def start(self, on_frame):
        self.on_frame = on_frame

    def send(self, payload):
        self.air.transmit(self, payload)

    def close(self):
        self.on_frame = None
