"""Receiver CLI: find and decode every frame in a WAV file.

    python receive.py --wav hello.wav
"""

import argparse

import framing
import modem


def main():
    p = argparse.ArgumentParser(description="Decode framed FSK audio to text.")
    p.add_argument("--wav", default="message.wav", help="input WAV file")
    args = p.parse_args()

    samples, rate = modem.read_wav(args.wav)
    if rate != modem.SAMPLE_RATE:
        raise SystemExit(f"expected {modem.SAMPLE_RATE} Hz audio, got {rate}")

    found = 0
    for payload, err in framing.receive_frames(samples):
        found += 1
        if err:
            print(f"[frame {found}] dropped: {err}")
        else:
            text = payload.decode("utf-8", errors="replace")
            print(f"[frame {found}] {len(payload)} bytes, CRC ok: {text}")
    if not found:
        print("no frame found")


if __name__ == "__main__":
    main()
