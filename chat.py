"""Two-way chat over sound.

Each person runs one node, with their own address and the other's:

    python chat.py --addr 1 --peer 2       # person A
    python chat.py --addr 2 --peer 1       # person B

Type a line and press Enter to send it. Messages go through the reliable
protocol (ACKs + retransmission), so you see when each one is delivered.
You can keep typing while a message is still being sent; lines are queued
and sent in order.

Commands: /stats  /verbose (show protocol packets)  /quit
"""

import argparse
import queue
import sys
import threading
import time

import modem
import reliable


class ChatSession:
    """Chat logic, separate from the console so it can be tested.

    submit(text) queues a message; a worker thread sends queued messages
    one at a time (the link is half duplex and stop-and-wait). Everything
    the user should see goes to `out(line)`; a transcript is kept in
    `history` as (time, who, text, status) tuples.
    """

    def __init__(self, node, peer, out=print, names=None):
        self.node = node
        self.peer = peer
        self.out = out
        self.names = names or {}
        self.history = []
        self._outbox = queue.Queue()
        self._lock = threading.Lock()
        self._sending = False
        self._worker = threading.Thread(target=self._send_loop, daemon=True)
        self._worker.start()

    def name(self, address):
        return self.names.get(address, f"node {address}")

    def submit(self, text):
        if not text:
            return
        pending = self._outbox.qsize() + (1 if self._sending else 0)
        note = f" (queued, {pending} ahead)" if pending else ""
        self.out(f"  ... sending{note}")
        self._outbox.put(text)

    def wait_until_sent(self, timeout=None):
        """Block until every queued message was delivered or failed."""
        done = threading.Event()
        self._outbox.put(done)
        return done.wait(timeout)

    def on_message(self, src, data):
        """Hook for reliable.Node(on_message=...)."""
        text = data.decode("utf-8", errors="replace")
        with self._lock:
            self.history.append((time.time(), src, text, "received"))
        self.out(f"[{time.strftime('%H:%M:%S')}] {self.name(src)}: {text}")

    def _send_loop(self):
        while True:
            item = self._outbox.get()
            if isinstance(item, threading.Event):
                item.set()
                continue
            self._sending = True
            t0 = time.monotonic()
            ok = self.node.send(self.peer, item.encode("utf-8"))
            elapsed = time.monotonic() - t0
            self._sending = False
            status = "delivered" if ok else "FAILED"
            with self._lock:
                self.history.append((time.time(), self.node.address, item,
                                     status))
            mark = "delivered" if ok else "NOT delivered (no ACK)"
            self.out(f"  [{mark} in {elapsed:.1f}s] you: {item}")

    def save_transcript(self, path):
        with open(path, "w", encoding="utf-8") as f:
            for t, who, text, status in self.history:
                stamp = time.strftime("%H:%M:%S", time.localtime(t))
                f.write(f"{stamp}  {self.name(who):8s} {status:9s} {text}\n")


def main():
    p = argparse.ArgumentParser(description="Two-way chat over sound.")
    p.add_argument("--addr", type=int, required=True, help="your address")
    p.add_argument("--peer", type=int, required=True,
                   help="the other person's address")
    p.add_argument("--name", help="your name (shown in the transcript)")
    p.add_argument("--peer-name", help="the other person's name")
    p.add_argument("--input", help="mic device index or name")
    p.add_argument("--output", help="speaker device index or name")
    p.add_argument("--retries", type=int, default=5)
    p.add_argument("--loss", type=float, default=0.0,
                   help="drop this fraction of received frames (demo)")
    p.add_argument("--log", help="save the chat transcript to this file")
    p.add_argument("--verbose", action="store_true",
                   help="show every DATA/ACK packet")
    modem.add_cli_args(p)
    args = p.parse_args()

    import audio
    print_lock = threading.Lock()
    verbose = [args.verbose]

    def out(line):
        with print_lock:
            print(line, flush=True)

    def log(msg):
        if verbose[0]:
            out(f"      {msg}")

    link = audio.AudioLink(baud=args.baud, guard=args.guard,
                           input_device=audio.parse_device(args.input, "input"),
                           output_device=audio.parse_device(args.output,
                                                            "output"))
    timeout = link.airtime(reliable.HEADER.size) + 1.5
    names = {args.addr: args.name or "you", args.peer: args.peer_name
             or f"node {args.peer}"}
    session = None
    node = reliable.Node(link, args.addr, timeout=timeout, retries=args.retries,
                         loss=args.loss, log=log,
                         on_message=lambda s, d: session.on_message(s, d))
    session = ChatSession(node, args.peer, out=out, names=names)

    out(f"chat over sound: you are node {args.addr}, talking to node "
        f"{args.peer} at {args.baud} baud.")
    out("type a message and press Enter. /stats /verbose /quit")
    try:
        for line in sys.stdin:
            line = line.strip()
            if line == "/quit":
                break
            elif line == "/stats":
                out("  " + ", ".join(f"{k}={v}" for k, v in
                                     sorted(node.stats.items()) if v))
            elif line == "/verbose":
                verbose[0] = not verbose[0]
                out(f"  verbose {'on' if verbose[0] else 'off'}")
            else:
                session.submit(line)
    except KeyboardInterrupt:
        pass
    out("  finishing queued messages...")
    session.wait_until_sent(timeout=120)
    link.close()        # waits for any ACK still playing
    if args.log:
        session.save_transcript(args.log)
        out(f"  transcript saved to {args.log}")
    out("bye")


if __name__ == "__main__":
    main()
