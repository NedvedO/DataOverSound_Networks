"""Audio I/O: send frames through the speaker and hear them through the mic.

This is the "wire": the only connection between sender and receiver is
sound travelling through the air.
"""

import queue
import threading
import traceback

import numpy as np
import sounddevice as sd

import framing
import modem

BLOCK_SECONDS = 0.1     # how much mic audio each callback delivers


def play(samples, device=None):
    """Play audio through the speaker and wait until it finishes."""
    sd.play(samples, modem.SAMPLE_RATE, device=device)
    sd.wait()


def listen(on_frame, device=None, on_level=None, stop=None,
           baud=modem.BAUD, guard=modem.GUARD):
    """Listen on the microphone forever, decoding frames as they arrive.

    on_frame(payload, err) is called for each frame found. on_level(rms),
    if given, gets the input level of every block (handy for checking the
    mic hears anything). stop() is polled; return True from it to quit.
    Ctrl+C also stops listening.
    """
    blocks = queue.Queue()

    def callback(indata, frames, time, status):
        blocks.put(indata[:, 0].copy())

    decoder = framing.StreamDecoder(baud=baud, guard=guard)
    block = int(BLOCK_SECONDS * modem.SAMPLE_RATE)
    with sd.InputStream(samplerate=modem.SAMPLE_RATE, channels=1,
                        dtype="float32", blocksize=block, device=device,
                        callback=callback):
        while not (stop and stop()):
            try:
                chunk = blocks.get(timeout=0.5)
            except queue.Empty:
                continue
            if on_level:
                on_level(float(np.sqrt(np.mean(chunk ** 2))))
            for payload, err in decoder.feed(chunk):
                on_frame(payload, err)


def loopback(payload, input_device=None, output_device=None,
             baud=modem.BAUD):
    """Play a frame and record the mic at the same time.

    Used to test one laptop's speaker -> air -> microphone path.
    Returns the recording.
    """
    audio = framing.frame_to_audio(payload, baud=baud)
    chunks = []

    def callback(indata, frames, time, status):
        chunks.append(indata[:, 0].copy())

    # Separate input and output streams (rather than sd.playrec) so the mic
    # and speaker may use different Windows audio APIs (MME, WASAPI, ...).
    with sd.InputStream(samplerate=modem.SAMPLE_RATE, channels=1,
                        dtype="float32", device=input_device,
                        callback=callback):
        play(audio, device=output_device)
        sd.sleep(300)    # let the tail of the sound reach the mic
    return np.concatenate(chunks) if chunks else np.zeros(0, np.float32)


class AudioLink:
    """The acoustic link used by the reliable protocol (reliable.Node).

    send(payload) plays one frame through the speaker. start(on_frame) runs
    the microphone decoder in a background thread and calls on_frame(payload)
    for every frame that passes its CRC. It is half duplex: one speaker, so
    sends are serialised, and the mic also hears this node's own frames (the
    protocol ignores them by address).
    """

    def __init__(self, baud=modem.BAUD, guard=modem.GUARD, input_device=None,
                 output_device=None):
        self.baud = baud
        self.guard = guard
        self.input_device = input_device
        self.output_device = output_device
        self._send_lock = threading.Lock()
        self._stopped = threading.Event()
        self._thread = None

    def start(self, on_frame):
        def handle(payload, err):
            if err is not None:
                return          # corrupted frame: dropped, like a bad CRC
            try:
                on_frame(payload)
            except Exception:
                traceback.print_exc()

        self._thread = threading.Thread(
            target=listen, daemon=True,
            kwargs=dict(on_frame=handle, device=self.input_device,
                        stop=self._stopped.is_set, baud=self.baud,
                        guard=self.guard))
        self._thread.start()

    def send(self, payload):
        audio = framing.frame_to_audio(payload, baud=self.baud)
        with self._send_lock:
            play(audio, device=self.output_device)

    def airtime(self, payload_len):
        """Seconds it takes to play a frame with this many payload bytes."""
        return framing.frame_airtime(payload_len, self.baud)

    def close(self):
        with self._send_lock:
            pass            # wait for a frame that is still playing
        self._stopped.set()
        if self._thread:
            self._thread.join(timeout=2)


def parse_device(value, kind):
    """CLI helper: pick a device by index ("12") or part of its name.

    kind is "input" or "output". Windows lists each device once per audio
    API (MME, DirectSound, WASAPI, ...), so a name usually matches several
    entries; take the first one that has channels in the right direction.
    """
    if value is None:
        return None
    if value.isdigit():
        return int(value)
    key = f"max_{kind}_channels"
    for i, dev in enumerate(sd.query_devices()):
        if value.lower() in dev["name"].lower() and dev[key] > 0:
            return i
    raise SystemExit(f"no {kind} device matching '{value}' "
                     "(list them with: python -m sounddevice)")
