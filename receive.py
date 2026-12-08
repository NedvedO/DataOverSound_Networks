"""Receiver CLI: decode FSK audio from a WAV file back to text.

    python receive.py --wav hello.wav
"""

import argparse

import modem


def main():
    p = argparse.ArgumentParser(description="Decode FSK audio to text.")
    p.add_argument("--wav", default="message.wav", help="input WAV file")
    p.add_argument("--start", type=int, default=0,
                   help="sample index where the first bit begins")
    args = p.parse_args()

    samples, rate = modem.read_wav(args.wav)
    if rate != modem.SAMPLE_RATE:
        raise SystemExit(f"expected {modem.SAMPLE_RATE} Hz audio, got {rate}")
    bits = modem.demodulate(samples, start=args.start)
    data = modem.bits_to_bytes(bits)
    print(f"{len(bits)} bits decoded")
    print(data.decode("utf-8", errors="replace"))


if __name__ == "__main__":
    main()
