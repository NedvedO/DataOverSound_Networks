"""Link layer: wrap payload bytes in a frame the receiver can find and check.

Frame layout (all fields sent most significant bit first):

    +-----------+-----------+-----------+-------------------+-----------+
    | preamble  | sync word |  length   |      payload      |  CRC-16   |
    |  32 bits  |  16 bits  |  16 bits  |  length * 8 bits  |  16 bits  |
    | 1010...10 |  0x2DD4   | (bytes)   |                   | CCITT     |
    +-----------+-----------+-----------+-------------------+-----------+

* Preamble: alternating bits. Gives the receiver a stretch of signal to
  lock on to before the real data starts.
* Sync word: a fixed pattern that marks exactly where the header begins.
  The receiver finds it by correlating the audio against the expected
  preamble+sync waveform.
* Length: payload size in bytes, so the receiver knows when to stop.
* CRC-16/CCITT-FALSE over length + payload: detects corrupted frames.
"""

import numpy as np

import modem

PREAMBLE_BITS = [1, 0] * 16
SYNC_WORD = 0x2DD4
MAX_PAYLOAD = 1024
# Normalized correlation (0..1) needed to accept a sync match. A real sync
# scores near 1.0; random payload bits or a window that only partly overlaps
# a frame (the rest being silence) can reach ~0.65, so stay well above that.
SYNC_THRESHOLD = 0.75


class FrameError(Exception):
    """Raised when a frame cannot be decoded or fails its CRC check.

    `end` is the sample where the frame claims to end, when the length field
    was readable; the receiver resumes its search there.
    """

    def __init__(self, message, end=None):
        super().__init__(message)
        self.end = end


def crc16_ccitt(data, crc=0xFFFF):
    """CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection."""
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def int_to_bits(value, width):
    return [(value >> i) & 1 for i in range(width - 1, -1, -1)]


def bits_to_int(bits):
    value = 0
    for b in bits:
        value = (value << 1) | b
    return value


SYNC_BITS = int_to_bits(SYNC_WORD, 16)
HEADER_BITS = PREAMBLE_BITS + SYNC_BITS


def build_frame(payload):
    """Payload bytes -> list of bits for one complete frame."""
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"payload too long ({len(payload)} > {MAX_PAYLOAD})")
    length = len(payload).to_bytes(2, "big")
    crc = crc16_ccitt(length + payload).to_bytes(2, "big")
    return HEADER_BITS + modem.bytes_to_bits(length + payload + crc)


def sync_template(sample_rate=modem.SAMPLE_RATE, baud=modem.BAUD):
    """The audio the preamble + sync word should sound like."""
    return modem.modulate(HEADER_BITS, sample_rate=sample_rate, baud=baud)


def _quadrature(signal):
    """The signal shifted by 90 degrees (imaginary part of its Hilbert
    analytic signal), computed with an FFT."""
    n = len(signal)
    spectrum = np.fft.fft(signal)
    h = np.zeros(n)
    h[0] = 1
    if n % 2 == 0:
        h[n // 2] = 1
        h[1:n // 2] = 2
    else:
        h[1:(n + 1) // 2] = 2
    return np.imag(np.fft.ifft(spectrum * h))


def correlate_sync(samples, template):
    """Normalized cross-correlation of `template` at every offset.

    Returns an array where entry i is the similarity (0..1) between the
    template and samples[i:i+len(template)]. FFTs keep this fast even for
    long recordings. Correlating against both the template and a 90-degree
    shifted copy makes the result independent of the signal's phase, which
    a real speaker -> air -> microphone path will change.
    """
    n, m = len(samples), len(template)
    if n < m:
        return np.zeros(0)
    size = 1 << (n + m - 1).bit_length()
    x = np.fft.rfft(samples, size)

    def corr(t):
        return np.fft.irfft(x * np.conj(np.fft.rfft(t, size)), size)[:n - m + 1]

    in_phase = corr(template)
    quad = corr(_quadrature(template))
    # Energy of each window of the input, via a running sum of squares.
    sq = np.concatenate([[0.0], np.cumsum(samples.astype(np.float64) ** 2)])
    window_energy = sq[m:] - sq[:-m]
    denom = np.sqrt(np.maximum(window_energy, 1e-12) * np.sum(template ** 2))
    score = np.sqrt(in_phase ** 2 + quad ** 2) / denom
    # Reject windows that only partly overlap a signal (one half loud, the
    # other half near-silent): normalization would otherwise inflate them.
    h = m // 2
    first_half = sq[h:n - m + 1 + h] - sq[:n - m + 1]
    second_half = window_energy - first_half
    balanced = np.minimum(first_half, second_half) >= 0.25 * np.maximum(
        first_half, second_half)
    return np.where(balanced, score, 0.0)


def find_sync(samples, search_from=0, threshold=SYNC_THRESHOLD,
              sample_rate=modem.SAMPLE_RATE, baud=modem.BAUD):
    """Sample index where the length field starts, or None if no frame."""
    template = sync_template(sample_rate, baud)
    corr = correlate_sync(samples[search_from:], template)
    if len(corr) == 0:
        return None
    above = np.flatnonzero(corr >= threshold)
    if len(above) == 0:
        return None
    # Take the best peak within one header length of the first hit, so a
    # partial match on the preamble doesn't win over the real alignment.
    first = above[0]
    window = corr[first:first + len(template)]
    best = first + int(window.argmax())
    return search_from + best + len(template)


def decode_after_sync(samples, start, sample_rate=modem.SAMPLE_RATE,
                      baud=modem.BAUD):
    """Decode length, payload and CRC that begin at sample `start`.

    Returns (payload, end_sample).
    """
    spb = modem.samples_per_bit(sample_rate, baud)
    length_bits = modem.demodulate(samples, start, 16, sample_rate, baud)
    if len(length_bits) < 16:
        raise FrameError("recording ends inside the length field")
    length = bits_to_int(length_bits)
    if length > MAX_PAYLOAD:
        raise FrameError(f"bad length field: {length}")
    body_bits = (length + 2) * 8
    body_start = start + 16 * spb
    bits = modem.demodulate(samples, body_start, body_bits, sample_rate, baud)
    if len(bits) < body_bits:
        raise FrameError("recording ends inside the frame")
    end = body_start + body_bits * spb
    body = modem.bits_to_bytes(bits)
    payload, crc = body[:length], int.from_bytes(body[length:], "big")
    expected = crc16_ccitt(length.to_bytes(2, "big") + payload)
    if crc != expected:
        raise FrameError(f"CRC mismatch (got {crc:04X}, want {expected:04X})",
                         end=end)
    return payload, end


def receive_frames(samples, sample_rate=modem.SAMPLE_RATE, baud=modem.BAUD):
    """Find and decode every frame in a recording.

    Yields (payload, None) for good frames and (None, FrameError) for frames
    whose sync was found but whose contents were corrupted.
    """
    pos = 0
    while True:
        start = find_sync(samples, pos, sample_rate=sample_rate, baud=baud)
        if start is None:
            return
        try:
            payload, pos = decode_after_sync(samples, start, sample_rate, baud)
            yield payload, None
        except FrameError as err:
            yield None, err
            # Skip the bad frame if its length was readable. Otherwise resume
            # right after its header: starting any earlier would let the
            # alternating preamble match again, shifted by 2 bits.
            pos = err.end if err.end is not None else start
