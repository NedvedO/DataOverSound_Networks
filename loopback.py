"""One-laptop test: play a frame through the speaker while recording the mic.

    python loopback.py "hello over the air"
    python loopback.py "hi" --save recording.wav   # keep what the mic heard

Shows whether the speaker -> air -> microphone channel works on this machine,
and how strong the received signal was.
"""

import argparse

import numpy as np

import audio
import framing
import modem


def main():
    p = argparse.ArgumentParser(description="Speaker-to-mic loopback test.")
    p.add_argument("message", nargs="?", default="hello over the air")
    p.add_argument("--input", help="input device index or name")
    p.add_argument("--output", help="output device index or name")
    p.add_argument("--save", help="save the mic recording to this WAV file")
    modem.add_cli_args(p)
    args = p.parse_args()

    payload = modem.text_to_bytes(args.message)
    print(f"sending {len(payload)} bytes through the speaker at "
          f"{args.baud} baud...")
    rec = audio.loopback(payload, audio.parse_device(args.input, "input"),
                         audio.parse_device(args.output, "output"),
                         baud=args.baud)
    if args.save:
        modem.write_wav(args.save, rec)
        print(f"recording saved to {args.save}")

    corr = framing.correlate_sync(rec, framing.sync_template(baud=args.baud))
    print(f"peak mic level {np.abs(rec).max():.3f}, "
          f"best sync match {corr.max() if len(corr) else 0:.2f} "
          f"(threshold {framing.SYNC_THRESHOLD})")

    frames = framing.receive_frames(rec, baud=args.baud, guard=args.guard)
    ok = [p for p, err in frames if err is None]
    for p_, err in frames:
        if err:
            print(f"frame dropped: {err}")
    if ok and ok[0] == payload:
        print(f"SUCCESS: received '{ok[0].decode('utf-8')}'")
    elif ok:
        print(f"received a different message: {ok[0]!r}")
    else:
        print("FAILED: no valid frame received. Try a louder volume, "
              "--save to inspect the recording, or another --input device.")


if __name__ == "__main__":
    main()
