"""Sender CLI: turn a text message into FSK audio.

    python send.py "hello world" --wav out.wav
"""

import argparse

import modem


def main():
    p = argparse.ArgumentParser(description="Encode text as FSK audio.")
    p.add_argument("message", help="text to send")
    p.add_argument("--wav", default="message.wav", help="output WAV file")
    args = p.parse_args()

    bits = modem.bytes_to_bits(modem.text_to_bytes(args.message))
    audio = modem.modulate(bits)
    modem.write_wav(args.wav, audio)
    print(f"{len(bits)} bits -> {len(audio) / modem.SAMPLE_RATE:.2f} s "
          f"of audio at {modem.BAUD} baud -> {args.wav}")


if __name__ == "__main__":
    main()
