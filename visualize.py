"""Draw what a transmission looks like: waveform, spectrogram, decoded frame.

    python visualize.py hello.wav                     # show on screen
    python visualize.py heard.wav --out heard.png     # save a PNG
    python visualize.py heard.wav --baud 25

Top: the raw waveform (loudness over time).
Middle: a spectrogram (frequency over time). The two FSK tones show up as
bright lines at 1200 Hz (bit 1) and 2200 Hz (bit 0).
Bottom: if a frame is found, the tone power the receiver measured for each
bit, with the frame fields (preamble, sync, length, payload, CRC) marked.
"""

import argparse

import numpy as np

import framing
import modem

FIELD_COLORS = {"preamble": "#9ecae1", "sync": "#fdae6b", "length": "#a1d99b",
                "payload": "#dadaeb", "CRC": "#fc9272"}


def frame_fields(payload_len):
    """(name, first_bit, last_bit) for each field of a frame."""
    sizes = [("preamble", len(framing.PREAMBLE_BITS)),
             ("sync", len(framing.SYNC_BITS)), ("length", 16),
             ("payload", payload_len * 8), ("CRC", 16)]
    fields, pos = [], 0
    for name, n in sizes:
        fields.append((name, pos, pos + n))
        pos += n
    return fields


def bit_powers(samples, start, num_bits, baud, guard):
    """Per-bit tone power at F1 and F0, as the demodulator measures it."""
    spb = modem.samples_per_bit(baud=baud)
    num_bits = min(num_bits, (len(samples) - start) // spb)
    skip = int(spb * guard)
    blocks = samples[start:start + num_bits * spb].astype(np.float64)
    blocks = blocks.reshape(num_bits, spb)[:, skip:]
    n = spb - skip
    t = np.arange(n) / modem.SAMPLE_RATE
    p1 = np.abs(blocks @ np.exp(-2j * np.pi * modem.F1 * t)) ** 2
    p0 = np.abs(blocks @ np.exp(-2j * np.pi * modem.F0 * t)) ** 2
    return p1, p0


def plot(samples, baud=modem.BAUD, guard=modem.GUARD, title=None):
    import matplotlib.pyplot as plt

    rate = modem.SAMPLE_RATE
    t = np.arange(len(samples)) / rate
    frames = framing.receive_frames(samples, baud=baud, guard=guard)
    good = [p for p, err in frames if err is None]

    fig, axes = plt.subplots(3, 1, figsize=(11, 8),
                             gridspec_kw={"height_ratios": [1, 2, 1.4]})
    ax_wave, ax_spec, ax_bits = axes

    ax_wave.plot(t, samples, lw=0.4, color="#3a6ea5")
    ax_wave.set_ylabel("amplitude")
    ax_wave.set_xlim(0, t[-1] if len(t) else 1)
    ax_wave.set_title(title or "Received audio")

    with np.errstate(divide="ignore"):     # log of exact silence
        ax_spec.specgram(samples, NFFT=1024, Fs=rate, noverlap=768,
                         cmap="magma", vmin=-140)
    ax_spec.set_ylim(0, 4000)
    ax_spec.set_ylabel("frequency (Hz)")
    ax_spec.set_xlabel("time (s)")
    for f, label in ((modem.F1, "1200 Hz = bit 1"), (modem.F0,
                                                       "2200 Hz = bit 0")):
        ax_spec.axhline(f, color="white", ls=":", lw=0.8)
        ax_spec.text(0.995, f + 80, label, color="white", fontsize=8,
                     ha="right", va="bottom",
                     transform=ax_spec.get_yaxis_transform(),
                     bbox=dict(facecolor="black", alpha=0.6, lw=0, pad=1.5))

    start = framing.find_sync(samples, baud=baud)
    if start is None or not good:
        ax_bits.text(0.5, 0.5, "no valid frame found", ha="center",
                     va="center", transform=ax_bits.transAxes)
        ax_bits.set_axis_off()
    else:
        payload = good[0]
        spb = modem.samples_per_bit(baud=baud)
        frame_start = start - len(framing.sync_template(baud=baud))
        bits = framing.build_frame(payload)
        p1, p0 = bit_powers(samples, frame_start, len(bits), baud, guard)
        x = np.arange(len(p1))
        ax_bits.bar(x, p1, width=0.9, color="#3a6ea5", label="1200 Hz power")
        ax_bits.bar(x, -p0, width=0.9, color="#d9534f", label="2200 Hz power")
        for name, a, b in frame_fields(len(payload)):
            ax_bits.axvspan(a - 0.5, b - 0.5, color=FIELD_COLORS[name],
                            alpha=0.35, lw=0)
            ax_bits.text((a + b) / 2, 1.02, name, ha="center", va="bottom",
                         fontsize=8, transform=ax_bits.get_xaxis_transform())
        ax_bits.axhline(0, color="black", lw=0.5)
        ax_bits.set_xlim(-0.5, len(p1) - 0.5)
        ax_bits.set_yticks([])
        ax_bits.set_xlabel(f"bit number (frame starts at "
                           f"{frame_start / rate:.2f} s, {baud} baud, "
                           f"{spb} samples per bit)")
        ax_bits.legend(loc="lower right", fontsize=8)
        text = payload.decode("utf-8", errors="replace")
        ax_bits.set_title(f'decoded: "{text}"  (CRC ok)', fontsize=10,
                          pad=16)
        # Shade the frame on the spectrogram too.
        ax_spec.axvspan(frame_start / rate,
                        (frame_start + len(bits) * spb) / rate,
                        color="white", alpha=0.06)

    fig.tight_layout()
    return fig


def main():
    p = argparse.ArgumentParser(description="Plot a transmission.")
    p.add_argument("wav", help="WAV file to plot (16-bit mono)")
    p.add_argument("--out", help="save to this image file instead of showing")
    p.add_argument("--title", help="plot title")
    modem.add_cli_args(p)
    args = p.parse_args()

    samples, rate = modem.read_wav(args.wav)
    if rate != modem.SAMPLE_RATE:
        raise SystemExit(f"expected {modem.SAMPLE_RATE} Hz audio, got {rate}")
    fig = plot(samples, args.baud, args.guard, args.title or args.wav)
    if args.out:
        fig.savefig(args.out, dpi=150)
        print(f"saved {args.out}")
    else:
        import matplotlib.pyplot as plt
        plt.show()


if __name__ == "__main__":
    main()
