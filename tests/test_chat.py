"""Chat session tests on the simulated medium (no sound)."""

import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import channel  # noqa: E402
import reliable  # noqa: E402
from chat import ChatSession  # noqa: E402

TIMEOUT = 0.15


class Screen:
    """Collects what a chat session would print."""

    def __init__(self):
        self.lines = []
        self.lock = threading.Lock()

    def __call__(self, line):
        with self.lock:
            self.lines.append(line)

    def text(self):
        with self.lock:
            return "\n".join(self.lines)


def make_session(air, addr, peer, **node_kw):
    screen = Screen()
    holder = {}
    node = reliable.Node(air.link(), addr, timeout=TIMEOUT, seed=addr,
                         on_message=lambda s, d: holder["s"].on_message(s, d),
                         **node_kw)
    session = ChatSession(node, peer, out=screen,
                          names={1: "alice", 2: "bob"})
    holder["s"] = session
    return session, screen


class TestChat(unittest.TestCase):
    def test_conversation(self):
        air = channel.SimulatedAir()
        alice, a_screen = make_session(air, 1, 2)
        bob, b_screen = make_session(air, 2, 1)
        alice.submit("hi bob")
        self.assertTrue(alice.wait_until_sent(5))
        bob.submit("hey alice 👋")
        self.assertTrue(bob.wait_until_sent(5))
        self.assertIn("alice: hi bob", b_screen.text())
        self.assertIn("[delivered", a_screen.text())
        self.assertIn("bob: hey alice 👋", a_screen.text())

    def test_queued_messages_arrive_in_order(self):
        air = channel.SimulatedAir(loss=0.2, seed=3)
        alice, _ = make_session(air, 1, 2, retries=20)
        bob, _ = make_session(air, 2, 1, retries=20)
        for i in range(5):
            alice.submit(f"line {i}")
        self.assertTrue(alice.wait_until_sent(30))
        received = [text for _, who, text, status in bob.history
                    if status == "received"]
        self.assertEqual(received, [f"line {i}" for i in range(5)])

    def test_both_type_at_once(self):
        # Both people send at the same moment: the protocol must sort it out.
        air = channel.SimulatedAir()
        alice, _ = make_session(air, 1, 2, retries=20)
        bob, _ = make_session(air, 2, 1, retries=20)
        alice.submit("from alice")
        bob.submit("from bob")
        self.assertTrue(alice.wait_until_sent(10))
        self.assertTrue(bob.wait_until_sent(10))
        got_a = [t for _, _, t, s in alice.history if s == "received"]
        got_b = [t for _, _, t, s in bob.history if s == "received"]
        self.assertEqual(got_a, ["from bob"])
        self.assertEqual(got_b, ["from alice"])

    def test_failed_delivery_is_reported(self):
        air = channel.SimulatedAir()
        screen = Screen()
        node = reliable.Node(air.link(), 1, timeout=0.05, retries=1)
        session = ChatSession(node, 9, out=screen)
        session.submit("is anyone there")
        self.assertTrue(session.wait_until_sent(5))
        self.assertIn("NOT delivered", screen.text())
        self.assertEqual(session.history[-1][3], "FAILED")

    def test_transcript(self):
        air = channel.SimulatedAir()
        alice, _ = make_session(air, 1, 2)
        bob, _ = make_session(air, 2, 1)
        alice.submit("saved line")
        alice.wait_until_sent(5)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.txt")
            bob.save_transcript(path)
            with open(path, encoding="utf-8") as f:
                text = f.read()
        self.assertIn("alice", text)
        self.assertIn("received", text)
        self.assertIn("saved line", text)


if __name__ == "__main__":
    unittest.main()
