"""Receiver CLI: decode framed FSK audio to text.

    python receive.py                 # listen on the microphone (Ctrl+C quits)
    python receive.py --wav in.wav    # decode a WAV file instead
"""

import argparse
import sys
import time

import framing
import modem


def report(payload, err):
    stamp = time.strftime("%H:%M:%S")
    if err:
        print(f"[{stamp}] frame dropped: {err}")
    else:
        text = payload.decode("utf-8", errors="replace")
        print(f"[{stamp}] {len(payload)} bytes, CRC ok: {text}")


def level_meter(rms):
    """One-line input level bar, overwritten in place."""
    bars = min(int(rms * 200), 40)
    sys.stdout.write(f"\rmic level |{'#' * bars:<40}| ")
    sys.stdout.flush()


def main():
    p = argparse.ArgumentParser(description="Decode framed FSK audio to text.")
    p.add_argument("--wav", help="decode a WAV file instead of the mic")
    p.add_argument("--device", help="input device index or name "
                   "(see: python -m sounddevice)")
    p.add_argument("--level", action="store_true",
                   help="show a live mic level meter")
    modem.add_cli_args(p)
    args = p.parse_args()

    if args.wav:
        samples, rate = modem.read_wav(args.wav)
        if rate != modem.SAMPLE_RATE:
            raise SystemExit(f"expected {modem.SAMPLE_RATE} Hz, got {rate}")
        frames = framing.receive_frames(samples, baud=args.baud,
                                        guard=args.guard)
        for payload, err in frames:
            report(payload, err)
        if not frames:
            print("no frame found")
        return

    import audio   # only needed for the mic; --wav works without it

    def on_frame(payload, err):
        if args.level:
            print()     # move off the level meter line
        report(payload, err)

    print(f"listening at {args.baud} baud... (Ctrl+C to stop)")
    try:
        audio.listen(on_frame, device=audio.parse_device(args.device, "input"),
                     on_level=level_meter if args.level else None,
                     baud=args.baud, guard=args.guard)
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
