"""Physical layer: binary FSK (frequency-shift keying) modulator.

Text -> bytes -> bits -> tones.
Tone mapping follows the old Bell 202 telephone modem:
    bit 1 -> F1 (1200 Hz, "mark")
    bit 0 -> F0 (2200 Hz, "space")
Each bit lasts 1/BAUD seconds. The phase runs on from one bit to the next
(continuous-phase FSK), so there are no clicks where the frequency changes.
"""

import wave

import numpy as np

SAMPLE_RATE = 44100   # samples per second
BAUD = 100            # bits per second
F1 = 1200.0           # Hz for a 1 bit (mark)
F0 = 2200.0           # Hz for a 0 bit (space)
AMPLITUDE = 0.6       # keep below 1.0 to avoid clipping the speaker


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
