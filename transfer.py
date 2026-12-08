"""Reliable transfer over sound (stop-and-wait ARQ with ACKs).

Run a receiver, then a sender, each with its own address:

    python transfer.py listen --addr 2
    python transfer.py send --addr 1 --to 2 "hello, reliably"

Both can run on one laptop (two terminals) or on two machines. Add
--loss 0.3 to either side to make it throw away 30% of the frames it hears,
or --drop-first 1 to lose exactly the first one, which shows the
retransmissions at work.
"""

import argparse
import time

import framing
import modem
import reliable


def make_node(args, on_message=None):
    import audio
    link = audio.AudioLink(baud=args.baud, guard=args.guard,
                           input_device=audio.parse_device(args.input, "input"),
                           output_device=audio.parse_device(args.output,
                                                            "output"))
    # Wait for the ACK long enough for it to be played and decoded: its
    # airtime plus slack for decoding and the other side's reaction time.
    ack_len = reliable.HEADER.size
    timeout = args.timeout or link.airtime(ack_len) + 1.5
    start = time.monotonic()

    def log(msg):
        print(f"[{time.monotonic() - start:6.1f}s] {msg}", flush=True)

    node = reliable.Node(link, args.addr, on_message=on_message,
                         timeout=timeout, retries=args.retries,
                         max_data=args.max_data, loss=args.loss,
                         drop_first=args.drop_first, log=log)
    log(f"node {args.addr} up: {args.baud} baud, ACK timeout {timeout:.1f}s, "
        f"{args.retries} retries"
        + (f", dropping {args.loss:.0%} of received frames" if args.loss
           else "")
        + (f", dropping the first {args.drop_first} received frame(s)"
           if args.drop_first else ""))
    return node, link, log


def print_stats(node):
    interesting = {k: v for k, v in sorted(node.stats.items()) if v}
    print("stats:", ", ".join(f"{k}={v}" for k, v in interesting.items())
          or "nothing happened")


def cmd_send(args):
    node, link, log = make_node(args)
    data = modem.text_to_bytes(args.message)
    pieces = len(reliable.fragment(data, args.max_data))
    log(f"sending {len(data)} bytes to node {args.to} in {pieces} packet(s)")
    t0 = time.monotonic()
    ok = node.send(args.to, data)
    elapsed = time.monotonic() - t0
    link.close()
    if ok:
        log(f"DELIVERED: all {pieces} packet(s) acknowledged in "
            f"{elapsed:.1f}s ({len(data) * 8 / elapsed:.1f} bit/s goodput "
            f"vs {args.baud} baud raw)")
    else:
        log("FAILED: no ACK after all retries")
    print_stats(node)
    raise SystemExit(0 if ok else 1)


def cmd_listen(args):
    def on_message(src, data):
        text = data.decode("utf-8", errors="replace")
        print(f"\n*** message from node {src}: {text}\n", flush=True)

    node, link, log = make_node(args, on_message)
    log("listening (Ctrl+C to stop)")
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    link.close()
    print()
    print_stats(node)


def main():
    p = argparse.ArgumentParser(description="Reliable transfer over sound.")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp):
        sp.add_argument("--addr", type=int, required=True,
                        help="this node's address (0-255)")
        sp.add_argument("--input", help="mic device index or name")
        sp.add_argument("--output", help="speaker device index or name")
        sp.add_argument("--loss", type=float, default=0.0,
                        help="drop this fraction of received frames (demo)")
        sp.add_argument("--drop-first", type=int, default=0, metavar="N",
                        help="drop the first N frames addressed to this node "
                        "(repeatable demo of retransmission)")
        sp.add_argument("--timeout", type=float,
                        help="seconds to wait for an ACK (default: ACK "
                        "airtime + 1.5 s)")
        sp.add_argument("--retries", type=int, default=5)
        sp.add_argument("--max-data", type=int, default=reliable.MAX_DATA,
                        help="max data bytes per packet")
        modem.add_cli_args(sp)

    s = sub.add_parser("send", help="send one message reliably")
    common(s)
    s.add_argument("--to", type=int, required=True, help="receiver address")
    s.add_argument("message")
    s.set_defaults(func=cmd_send)

    lp = sub.add_parser("listen", help="receive messages and ACK them")
    common(lp)
    lp.set_defaults(func=cmd_listen)

    args = p.parse_args()
    if args.max_data + reliable.HEADER.size > framing.MAX_PAYLOAD:
        p.error("--max-data too large")
    args.func(args)


if __name__ == "__main__":
    main()
