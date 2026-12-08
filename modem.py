"""Physical layer: binary FSK (frequency-shift keying) modulator.

Text -> bytes -> bits -> tones.
Tone mapping follows the old Bell 202 telephone modem:
    bit 1 -> F1 (1200 Hz, "mark")
    bit 0 -> F0 (2200 Hz, "space")
Each bit lasts 1/BAUD seconds. The phase runs on from one bit to the next
(continuous-phase FSK), so there are no clicks where the frequency changes.

Over the air, a room keeps echoing each tone for a few milliseconds after it
stops. The receiver therefore ignores the first GUARD fraction of every bit
(an "echo guard", like the guard interval in Wi-Fi's OFDM symbols) and only
measures the tone once the previous bit's echo has faded.
"""

import wave

import numpy as np

SAMPLE_RATE = 44100   # samples per second
BAUD = 50             # bits per second (20 ms per bit: long enough for
                      # room echo to die down; 100 baud failed on a laptop)
F1 = 1200.0           # Hz for a 1 bit (mark)
F0 = 2200.0           # Hz for a 0 bit (space)
AMPLITUDE = 0.6       # keep below 1.0 to avoid clipping the speaker
GUARD = 0.25          # fraction of each bit skipped by the receiver


def samples_per_bit(sample_rate=SAMPLE_RATE, baud=BAUD):
    return int(round(sample_rate / baud))


def text_to_bytes(text):
    return text.encode("utf-8")


def bytes_to_bits(data):
    """Bytes -> list of 0/1 ints, most significant bit first."""
    bits = []
    for byte in data:
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)
    return bits


def bits_to_bytes(bits):
    """Inverse of bytes_to_bits. Ignores any trailing partial byte."""
    out = bytearray()
    for i in range(0, len(bits) - len(bits) % 8, 8):
        byte = 0
        for b in bits[i:i + 8]:
            byte = (byte << 1) | (b & 1)
        out.append(byte)
    return bytes(out)


def modulate(bits, sample_rate=SAMPLE_RATE, baud=BAUD, f0=F0, f1=F1,
             amplitude=AMPLITUDE):
    """Bits -> float32 audio samples in [-1, 1] (continuous-phase FSK)."""
    spb = samples_per_bit(sample_rate, baud)
    if not bits:
        return np.zeros(0, dtype=np.float32)
    # Instantaneous frequency for every sample, then integrate to get phase.
    freqs = np.repeat([f1 if b else f0 for b in bits], spb)
    phase = 2 * np.pi * np.cumsum(freqs) / sample_rate
    return (amplitude * np.sin(phase)).astype(np.float32)


def goertzel_power(block, freq, sample_rate=SAMPLE_RATE):
    """Signal power at one frequency in a block of samples.

    The Goertzel algorithm is a single-frequency DFT: much cheaper than a
    full FFT when we only care about two tones. Using the exact frequency
    (not the nearest DFT bin) keeps it accurate for short blocks.
    """
    coeff = 2 * np.cos(2 * np.pi * freq / sample_rate)
    s_prev = s_prev2 = 0.0
    for x in block:
        s = x + coeff * s_prev - s_prev2
        s_prev2, s_prev = s_prev, s
    return s_prev2 ** 2 + s_prev ** 2 - coeff * s_prev * s_prev2


def demodulate(samples, start=0, num_bits=None, sample_rate=SAMPLE_RATE,
               baud=BAUD, f0=F0, f1=F1, guard=0.0):
    """Audio -> bits. Assumes bit 0 begins at sample index `start`.

    For each bit-long window, compare the power at F1 and F0; the louder
    tone wins. The first `guard` fraction of each window is skipped so echo
    of the previous bit doesn't count. If num_bits is None, decode every
    full window available.
    """
    spb = samples_per_bit(sample_rate, baud)
    available = (len(samples) - start) // spb
    if num_bits is None or num_bits > available:
        num_bits = max(available, 0)
    if num_bits == 0:
        return []
    skip = int(spb * guard)
    blocks = np.asarray(samples[start:start + num_bits * spb],
                        dtype=np.float64).reshape(num_bits, spb)[:, skip:]
    # Same result as goertzel_power() on each block, but computed for every
    # bit at once: the power at frequency f is |sum(x[n] * e^(-j2πfn/rate))|².
    n = spb - skip
    p1 = np.abs(blocks @ _tone_vector(f1, n, sample_rate)) ** 2
    p0 = np.abs(blocks @ _tone_vector(f0, n, sample_rate)) ** 2
    return (p1 > p0).astype(int).tolist()


def _tone_vector(freq, n, sample_rate):
    """Complex exponential at `freq` for an n-sample block."""
    return np.exp(-2j * np.pi * freq * np.arange(n) / sample_rate)


def add_cli_args(parser, guard=True):
    """Add the shared --baud (and --guard) options to a CLI parser."""
    parser.add_argument("--baud", type=int, default=BAUD,
                        help=f"bits per second (default {BAUD}); sender and "
                        "receiver must match")
    if guard:
        parser.add_argument("--guard", type=float, default=GUARD,
                            help="fraction of each bit the receiver skips to "
                            f"avoid room echo (default {GUARD})")


def write_wav(path, samples, sample_rate=SAMPLE_RATE):
    """Save float samples as a 16-bit mono WAV file."""
    pcm = np.clip(samples, -1.0, 1.0)
    pcm = (pcm * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())


def read_wav(path):
    """Load a 16-bit mono WAV file -> (float32 samples, sample_rate)."""
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError("expected 16-bit mono WAV")
        rate = w.getframerate()
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32767, rate
