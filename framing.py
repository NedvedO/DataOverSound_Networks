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


LEAD_SECONDS = 0.3   # silence around each frame when it is played


def frame_to_audio(payload, baud=modem.BAUD, lead=LEAD_SECONDS):
    """Payload bytes -> audio for one frame, with silence before and after."""
    pad = np.zeros(int(lead * modem.SAMPLE_RATE), dtype=np.float32)
    return np.concatenate([pad, modem.modulate(build_frame(payload), baud=baud),
                           pad])


def frame_airtime(payload_len, baud=modem.BAUD, lead=LEAD_SECONDS):
    """Seconds of audio frame_to_audio() produces for a payload length."""
    bits = len(HEADER_BITS) + 16 + payload_len * 8 + 16
    return bits / baud + 2 * lead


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


class IncompleteFrame(FrameError):
    """The audio ends before the frame does: wait for more samples."""


def _locate_sync(corr, m, threshold):
    """Find the sync peak in a correlation array.

    Returns (status, index): ("none", None) if nothing crosses the threshold,
    ("pending", first) if a match starts but its peak region isn't fully
    recorded yet, or ("found", best) with the index of the best alignment.
    """
    above = np.flatnonzero(corr >= threshold)
    if len(above) == 0:
        return "none", None
    # Take the best peak within one header length of the first hit, so a
    # partial match on the preamble doesn't win over the real alignment.
    first = int(above[0])
    if first + m > len(corr):
        return "pending", first
    return "found", first + int(corr[first:first + m].argmax())


def find_sync(samples, search_from=0, threshold=SYNC_THRESHOLD,
              sample_rate=modem.SAMPLE_RATE, baud=modem.BAUD):
    """Sample index where the length field starts, or None if no frame."""
    template = sync_template(sample_rate, baud)
    corr = correlate_sync(samples[search_from:], template)
    status, best = _locate_sync(corr, len(template), threshold)
    if status == "none":
        return None
    if status == "pending":
        best = best + int(corr[best:].argmax())
    return search_from + best + len(template)


def decode_after_sync(samples, start, sample_rate=modem.SAMPLE_RATE,
                      baud=modem.BAUD, guard=modem.GUARD):
    """Decode length, payload and CRC that begin at sample `start`.

    Returns (payload, end_sample). Raises IncompleteFrame if the samples run
    out before the frame does, FrameError if the frame is bad.
    """
    spb = modem.samples_per_bit(sample_rate, baud)
    length_bits = modem.demodulate(samples, start, 16, sample_rate, baud,
                                   guard=guard)
    if len(length_bits) < 16:
        raise IncompleteFrame("recording ends inside the length field")
    length = bits_to_int(length_bits)
    if length > MAX_PAYLOAD:
        raise FrameError(f"bad length field: {length}")
    body_bits = (length + 2) * 8
    body_start = start + 16 * spb
    end = body_start + body_bits * spb
    bits = modem.demodulate(samples, body_start, body_bits, sample_rate, baud,
                            guard=guard)
    if len(bits) < body_bits:
        raise IncompleteFrame("recording ends inside the frame", end=end)
    body = modem.bits_to_bytes(bits)
    payload, crc = body[:length], int.from_bytes(body[length:], "big")
    expected = crc16_ccitt(length.to_bytes(2, "big") + payload)
    if crc != expected:
        raise FrameError(f"CRC mismatch (got {crc:04X}, want {expected:04X})",
                         end=end)
    return payload, end


class StreamDecoder:
    """Decode frames from audio that arrives in chunks (e.g. a microphone).

    feed() each chunk as it arrives; it returns the frames completed so far
    as (payload, None) or (None, FrameError) pairs. Only the samples that
    could still be part of a frame are kept, so memory stays bounded while
    the line is idle.
    """

    def __init__(self, sample_rate=modem.SAMPLE_RATE, baud=modem.BAUD,
                 threshold=SYNC_THRESHOLD, guard=modem.GUARD):
        self.sample_rate = sample_rate
        self.baud = baud
        self.guard = guard
        self.threshold = threshold
        self.template = sync_template(sample_rate, baud)
        self.buf = np.zeros(0, dtype=np.float32)
        # Don't search again until buf holds this many samples: a new search
        # can't find anything until enough new audio has arrived.
        self.need = 0
        self.spb = modem.samples_per_bit(sample_rate, baud)

    def feed(self, chunk):
        self.buf = np.concatenate([self.buf, np.asarray(chunk, np.float32)])
        if len(self.buf) < self.need:
            return []       # nothing new to find yet
        self.need = 0
        results = []
        m = len(self.template)
        while True:
            corr = correlate_sync(self.buf, self.template)
            status, best = _locate_sync(corr, m, self.threshold)
            if status == "none":
                # Keep just enough to catch a header that straddles chunks,
                # and look again once at least one more bit has arrived.
                self.buf = self.buf[-(m - 1):] if m > 1 else self.buf[:0]
                self.need = len(self.buf) + self.spb
                return results
            if status == "pending":
                # A match has started; its peak region needs 2m-1 samples.
                self.buf = self.buf[best:]
                self.need = 2 * m - 1
                return results
            start = best + m
            try:
                payload, end = decode_after_sync(self.buf, start,
                                                 self.sample_rate, self.baud,
                                                 self.guard)
            except IncompleteFrame as err:
                self.buf = self.buf[best:]      # wait for the rest
                if err.end is not None:
                    self.need = err.end - best
                return results
            except FrameError as err:
                results.append((None, err))
                # Skip the bad frame if its length was readable. Otherwise
                # resume right after its header: starting any earlier would
                # let the alternating preamble match again, shifted 2 bits.
                self.buf = self.buf[err.end if err.end is not None else start:]
                continue
            results.append((payload, None))
            self.buf = self.buf[end:]

    def flush(self):
        """End of audio: report a frame that was cut off, if any."""
        results = []
        m = len(self.template)
        corr = correlate_sync(self.buf, self.template)
        status, best = _locate_sync(corr, m, self.threshold)
        if status != "none":
            if status == "pending":
                best = best + int(corr[best:].argmax())
            try:
                decode_after_sync(self.buf, best + m, self.sample_rate,
                                  self.baud, self.guard)
            except FrameError as err:
                results.append((None, err))
        self.buf = self.buf[:0]
        self.need = 0
        return results


def receive_frames(samples, sample_rate=modem.SAMPLE_RATE, baud=modem.BAUD,
                   guard=modem.GUARD):
    """Find and decode every frame in a complete recording.

    Returns a list of (payload, None) for good frames and (None, FrameError)
    for frames whose sync was found but whose contents were bad or cut off.
    """
    decoder = StreamDecoder(sample_rate, baud, guard=guard)
    return decoder.feed(samples) + decoder.flush()
