"""Sender CLI: turn a text message into a framed FSK audio file.

    python send.py "hello world" --wav out.wav
"""

import argparse

import numpy as np

import framing
import modem

LEAD_SECONDS = 0.3   # silence before and after the frame


def main():
    p = argparse.ArgumentParser(description="Encode text as framed FSK audio.")
    p.add_argument("message", help="text to send")
    p.add_argument("--wav", default="message.wav", help="output WAV file")
    args = p.parse_args()

    payload = modem.text_to_bytes(args.message)
    bits = framing.build_frame(payload)
    pad = np.zeros(int(LEAD_SECONDS * modem.SAMPLE_RATE), dtype=np.float32)
    audio = np.concatenate([pad, modem.modulate(bits), pad])
    modem.write_wav(args.wav, audio)
    print(f"{len(payload)} byte payload -> {len(bits)} bit frame -> "
          f"{len(audio) / modem.SAMPLE_RATE:.2f} s of audio at "
          f"{modem.BAUD} baud -> {args.wav}")


if __name__ == "__main__":
    main()
