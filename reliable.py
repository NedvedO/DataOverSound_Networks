"""Transport layer: reliable delivery over a lossy acoustic link.

Stop-and-wait ARQ (Automatic Repeat reQuest), the simplest reliable data
transfer protocol (rdt 3.0 in Kurose & Ross):

1. The sender transmits one DATA packet and starts a timer.
2. The receiver checks the frame's CRC (link layer). If it is good, it
   delivers the data and sends back an ACK carrying the same sequence number.
3. If the sender gets that ACK before the timer runs out, it moves on to the
   next packet. Otherwise it assumes the DATA or the ACK was lost and sends
   the same packet again (up to `retries` times).
4. A lost ACK makes the receiver see the same DATA twice. The sequence number
   lets it recognise the duplicate: it ACKs it again but doesn't deliver it
   twice.

Long messages are split into fragments of at most `max_data` bytes; the last
fragment carries the LAST flag and the receiver reassembles the message.

Packet layout (the payload of one link-layer frame):

    +------+-----+-----+-----+-------+------------------+
    | type | src | dst | seq | flags |  data (DATA only) |
    |  1B  | 1B  | 1B  | 1B  |  1B   |   0..max_data B   |
    +------+-----+-----+-----+-------+------------------+

Addresses let several nodes share the air and let a node ignore its own
transmissions, which its microphone also hears.
"""

import queue
import random
import struct
import threading
import time
from collections import Counter, namedtuple

DATA = 1
ACK = 2
FLAG_LAST = 0x01

HEADER = struct.Struct(">BBBBB")
MAX_DATA = 32

Packet = namedtuple("Packet", "type src dst seq flags data")


def encode(ptype, src, dst, seq, flags=0, data=b""):
    return HEADER.pack(ptype, src, dst, seq, flags) + data


def decode(payload):
    if len(payload) < HEADER.size:
        raise ValueError("packet too short")
    ptype, src, dst, seq, flags = HEADER.unpack_from(payload)
    if ptype not in (DATA, ACK):
        raise ValueError(f"unknown packet type {ptype}")
    return Packet(ptype, src, dst, seq, flags, payload[HEADER.size:])


def fragment(data, max_data=MAX_DATA):
    """Split a message into pieces; an empty message is one empty piece."""
    return [data[i:i + max_data] for i in range(0, len(data), max_data)] or [b""]


class Node:
    """One endpoint of the reliable protocol.

    `link` is anything with start(on_frame) and send(payload): the real
    AudioLink (speaker + mic) or a simulated one for tests. `on_message`
    is called with (src, data) for every complete message received.
    """

    def __init__(self, link, address, on_message=None, timeout=5.0,
                 retries=5, max_data=MAX_DATA, loss=0.0, drop_first=0,
                 log=None, seed=None):
        if not 0 <= address < 256:
            raise ValueError("address must be 0..255")
        self.link = link
        self.address = address
        self.on_message = on_message or (lambda src, data: None)
        self.timeout = timeout
        self.retries = retries
        self.max_data = max_data
        self.loss = loss            # drop this fraction of received frames
        self.drop_first = drop_first  # ...and always the first N (demos)
        self.log = log or (lambda msg: None)
        self.rng = random.Random(seed)
        self.stats = Counter()
        self._acks = queue.Queue()
        self._send_lock = threading.Lock()
        self._recv_lock = threading.Lock()
        # A random starting sequence number, so a restarted sender is not
        # mistaken for a duplicate of its previous session.
        self._next_seq = {}
        self._expected = {}         # per source: next seq we expect
        self._partial = {}          # per source: fragments so far
        link.start(self._on_frame)

    # ---------------------------------------------------------------- send
    def send(self, dst, data):
        """Reliably send bytes to `dst`. Blocks; returns True if every
        fragment was acknowledged, False if one ran out of retries."""
        with self._send_lock:
            pieces = fragment(data, self.max_data)
            for i, piece in enumerate(pieces):
                seq = self._next_seq.setdefault(dst, self.rng.randrange(256))
                flags = FLAG_LAST if i == len(pieces) - 1 else 0
                packet = encode(DATA, self.address, dst, seq, flags, piece)
                if not self._send_until_acked(dst, seq, packet, i, len(pieces)):
                    self.stats["failed"] += 1
                    return False
                self._next_seq[dst] = (seq + 1) % 256
            self.stats["messages_sent"] += 1
            return True

    def _send_until_acked(self, dst, seq, packet, index, total):
        for attempt in range(1, self.retries + 2):
            self._drain_acks()
            what = "send" if attempt == 1 else f"RETRANSMIT #{attempt - 1}"
            self.log(f"-> DATA seq {seq} ({index + 1}/{total}, "
                     f"{len(packet) - HEADER.size} B) {what}")
            self.stats["data_sent"] += 1
            if attempt > 1:
                self.stats["retransmissions"] += 1
            self.link.send(packet)
            # Random extra wait so two nodes that keep colliding drift apart.
            deadline = (time.monotonic() + self.timeout +
                        self.rng.uniform(0, 0.2 * self.timeout))
            if self._wait_for_ack(dst, seq, deadline):
                self.log(f"<- ACK seq {seq}")
                return True
            self.stats["timeouts"] += 1
            self.log(f"   timeout waiting for ACK {seq}")
        self.log(f"   giving up on seq {seq} after {self.retries} retries")
        return False

    def _wait_for_ack(self, dst, seq, deadline):
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            try:
                src, ack_seq = self._acks.get(timeout=remaining)
            except queue.Empty:
                return False
            if src == dst and ack_seq == seq:
                return True
            # An ACK for an older packet (a late duplicate): ignore it.

    def _drain_acks(self):
        while not self._acks.empty():
            self._acks.get_nowait()

    # ------------------------------------------------------------- receive
    def _on_frame(self, payload):
        """Called by the link for every frame that passed its CRC check."""
        try:
            pkt = decode(payload)
        except ValueError:
            self.stats["bad_packets"] += 1
            return
        if pkt.src == self.address or pkt.dst != self.address:
            return      # our own echo, or addressed to another node
        if self.drop_first > 0 or (self.loss and
                                   self.rng.random() < self.loss):
            # Simulated loss (--loss / --drop-first), applied only to frames
            # meant for us.
            self.drop_first = max(self.drop_first - 1, 0)
            self.stats["dropped_on_purpose"] += 1
            kind = "ACK" if pkt.type == ACK else "DATA"
            self.log(f"   (pretending {kind} seq {pkt.seq} was lost)")
            return
        if pkt.type == ACK:
            self._acks.put((pkt.src, pkt.seq))
        else:
            with self._recv_lock:
                self._on_data(pkt)

    def _on_data(self, pkt):
        expected = self._expected.get(pkt.src)
        if expected is not None and pkt.seq == (expected - 1) % 256:
            # We already have this one; our ACK must have been lost.
            self.stats["duplicates"] += 1
            self.log(f"<- DATA seq {pkt.seq} from {pkt.src} (duplicate, "
                     "ACKing again)")
        else:
            if expected is not None and pkt.seq != expected:
                # Sender restarted with a new sequence number: start over.
                self._partial.pop(pkt.src, None)
            self.stats["data_received"] += 1
            self.log(f"<- DATA seq {pkt.seq} from {pkt.src} "
                     f"({len(pkt.data)} B)")
            self._expected[pkt.src] = (pkt.seq + 1) % 256
            parts = self._partial.setdefault(pkt.src, [])
            parts.append(pkt.data)
            if pkt.flags & FLAG_LAST:
                del self._partial[pkt.src]
                self.stats["messages_received"] += 1
                self.on_message(pkt.src, b"".join(parts))
        self.log(f"-> ACK seq {pkt.seq} to {pkt.src}")
        self.stats["acks_sent"] += 1
        self.link.send(encode(ACK, self.address, pkt.src, pkt.seq))
