"""Sender CLI: send a text message as framed FSK audio.

    python send.py "hello world"                # play through the speaker
    python send.py "hello world" --wav out.wav  # write a WAV file instead
"""

import argparse

import framing
import modem


def main():
    p = argparse.ArgumentParser(description="Send text as framed FSK audio.")
    p.add_argument("message", help="text to send")
    p.add_argument("--wav", help="write a WAV file instead of playing")
    p.add_argument("--device", help="output device index or name "
                   "(see: python -m sounddevice)")
    modem.add_cli_args(p, guard=False)
    args = p.parse_args()

    payload = modem.text_to_bytes(args.message)
    if len(payload) > framing.MAX_PAYLOAD:
        raise SystemExit(f"message too long ({len(payload)} bytes, "
                         f"max {framing.MAX_PAYLOAD})")

    samples = framing.frame_to_audio(payload, baud=args.baud)
    seconds = len(samples) / modem.SAMPLE_RATE
    if args.wav:
        modem.write_wav(args.wav, samples)
        print(f"{len(payload)} bytes -> {seconds:.2f} s -> {args.wav}")
    else:
        import audio   # only needed for the speaker; --wav works without it
        print(f"playing {len(payload)} bytes ({seconds:.2f} s at "
              f"{args.baud} baud)...")
        audio.play(samples, device=audio.parse_device(args.device, "output"))
        print("done")


if __name__ == "__main__":
    main()
