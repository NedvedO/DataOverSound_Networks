"""Stop-and-wait ARQ tests on a simulated (frame-level) lossy medium."""

import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import channel  # noqa: E402
import reliable  # noqa: E402

TIMEOUT = 0.15      # seconds; the simulated air delivers in 0.01 s


class Inbox:
    def __init__(self):
        self.messages = []
        self.event = threading.Event()

    def __call__(self, src, data):
        self.messages.append((src, data))
        self.event.set()


def make_pair(air, **kw):
    inbox = Inbox()
    a = reliable.Node(air.link(), 1, timeout=TIMEOUT, seed=1, **kw)
    b = reliable.Node(air.link(), 2, on_message=inbox, timeout=TIMEOUT,
                      seed=2, **kw)
    return a, b, inbox


def nth_matching(n, predicate):
    """A drop() function that loses only the n-th payload matching."""
    seen = [0]

    def drop(payload):
        if predicate(payload):
            seen[0] += 1
            return seen[0] == n
        return False
    return drop


def is_type(ptype):
    return lambda p: reliable.decode(p).type == ptype


class TestPackets(unittest.TestCase):
    def test_round_trip(self):
        raw = reliable.encode(reliable.DATA, 1, 2, 200, reliable.FLAG_LAST,
                              b"hi")
        self.assertEqual(reliable.decode(raw),
                         reliable.Packet(reliable.DATA, 1, 2, 200,
                                         reliable.FLAG_LAST, b"hi"))

    def test_rejects_garbage(self):
        with self.assertRaises(ValueError):
            reliable.decode(b"\x01")
        with self.assertRaises(ValueError):
            reliable.decode(bytes([9, 1, 2, 3, 0]))

    def test_fragment(self):
        self.assertEqual(reliable.fragment(b"abcdefg", 3),
                         [b"abc", b"def", b"g"])
        self.assertEqual(reliable.fragment(b"", 3), [b""])


class TestARQ(unittest.TestCase):
    def test_clean_delivery(self):
        a, b, inbox = make_pair(channel.SimulatedAir())
        self.assertTrue(a.send(2, b"hello"))
        self.assertTrue(inbox.event.wait(1))
        self.assertEqual(inbox.messages, [(1, b"hello")])
        self.assertEqual(a.stats["retransmissions"], 0)

    def test_lost_data_is_retransmitted(self):
        air = channel.SimulatedAir(drop=nth_matching(1, is_type(reliable.DATA)))
        a, b, inbox = make_pair(air)
        self.assertTrue(a.send(2, b"try again"))
        self.assertEqual(inbox.messages, [(1, b"try again")])
        self.assertEqual(a.stats["retransmissions"], 1)
        self.assertEqual(b.stats["duplicates"], 0)

    def test_lost_ack_gives_duplicate_not_double_delivery(self):
        air = channel.SimulatedAir(drop=nth_matching(1, is_type(reliable.ACK)))
        a, b, inbox = make_pair(air)
        self.assertTrue(a.send(2, b"once only"))
        self.assertEqual(a.stats["retransmissions"], 1)
        self.assertEqual(b.stats["duplicates"], 1)
        self.assertEqual(inbox.messages, [(1, b"once only")])

    def test_gives_up_when_peer_is_gone(self):
        air = channel.SimulatedAir()
        a = reliable.Node(air.link(), 1, timeout=0.05, retries=2, seed=1)
        self.assertFalse(a.send(9, b"anyone?"))
        self.assertEqual(a.stats["data_sent"], 3)       # 1 + 2 retries
        self.assertEqual(a.stats["failed"], 1)

    def test_fragmented_message_reassembled(self):
        a, b, inbox = make_pair(channel.SimulatedAir(), max_data=4)
        text = b"a longer message in pieces"
        self.assertTrue(a.send(2, text))
        self.assertEqual(inbox.messages, [(1, text)])
        self.assertEqual(a.stats["data_sent"], 7)       # ceil(26 / 4)

    def test_heavy_random_loss(self):
        # 30% of all frames (DATA and ACK) vanish; every message must still
        # arrive exactly once and in order.
        air = channel.SimulatedAir(loss=0.3, seed=7)
        a, b, inbox = make_pair(air, retries=20, max_data=8)
        sent = [f"message {i}".encode() for i in range(8)]
        for m in sent:
            self.assertTrue(a.send(2, m))
        self.assertEqual(inbox.messages, [(1, m) for m in sent])
        self.assertGreater(a.stats["retransmissions"], 0)

    def test_ignores_own_echo_and_other_addresses(self):
        air = channel.SimulatedAir()
        inbox_c = Inbox()
        a, b, inbox_b = make_pair(air)
        reliable.Node(air.link(), 3, on_message=inbox_c, timeout=TIMEOUT)
        self.assertTrue(a.send(2, b"for b"))
        self.assertEqual(inbox_b.messages, [(1, b"for b")])
        self.assertEqual(inbox_c.messages, [])
        self.assertEqual(a.stats["data_received"], 0)

    def test_both_directions(self):
        air = channel.SimulatedAir()
        inbox_a, inbox_b = Inbox(), Inbox()
        a = reliable.Node(air.link(), 1, on_message=inbox_a, timeout=TIMEOUT)
        b = reliable.Node(air.link(), 2, on_message=inbox_b, timeout=TIMEOUT)
        self.assertTrue(a.send(2, b"ping"))
        self.assertTrue(b.send(1, b"pong"))
        self.assertEqual(inbox_b.messages, [(1, b"ping")])
        self.assertEqual(inbox_a.messages, [(2, b"pong")])

    def test_drop_first_on_sender_loses_first_ack(self):
        a, b, inbox = make_pair(channel.SimulatedAir())
        a.drop_first = 1
        self.assertTrue(a.send(2, b"x"))
        self.assertEqual(a.stats["retransmissions"], 1)
        self.assertEqual(b.stats["duplicates"], 1)
        self.assertEqual(inbox.messages, [(1, b"x")])

    def test_intentional_receive_loss(self):
        # The --loss option: the receiver discards frames it did hear.
        a, b, inbox = make_pair(channel.SimulatedAir(), retries=30)
        b.loss = 0.5
        self.assertTrue(a.send(2, b"lossy demo"))
        self.assertEqual(inbox.messages, [(1, b"lossy demo")])


if __name__ == "__main__":
    unittest.main()
