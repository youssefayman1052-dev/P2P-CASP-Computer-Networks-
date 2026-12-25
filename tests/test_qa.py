import sys
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from analysis import analyze_experiments as a
from client import ChunkManager
from server import TokenBucket
import protocol as p


class Regression(unittest.TestCase):
    def test_metrics(self):
        m = a.parse_client_log(
            ROOT / "data" / "experiments" / "scenario1_baseline" / "run1" / "client1_output.txt"
        )
        self.assertEqual(m["signaling_bytes"], 14376)
        self.assertEqual(m["chunk_data_bytes"], 8192)
        self.assertEqual(m["rtt_peer_count"], 3)
        self.assertAlmostEqual(m["mean_rtt_per_peer_ms"], (1.49+1.64+1.44)/3)

    def test_pacing(self):
        with patch("server.time.monotonic", side_effect=[0, 0, 0, .02]), patch("server.time.sleep") as sleep:
            b = TokenBucket(50000)
            self.assertTrue(b.try_consume(125))
            b.wait_consume(125)
            sleep.assert_called_once_with(.02)
            self.assertEqual(b.tokens, 0)

    def test_bitmap(self):
        for ids in (set(), set(range(256)), {0, 7, 255}, set(range(0, 256, 2))):
            self.assertEqual(p.decode_bitmap(*p.encode_bitmap(ids)), ids)

    def test_mtu(self):
        wire = p.pack_packet(p.MsgType.CHUNK_REQ, 1, 1, bytes(1184))
        self.assertEqual(len(wire), 1200)
        with self.assertRaises(p.ProtocolError):
            p.pack_packet(p.MsgType.CHUNK_REQ, 1, 1, bytes(1185))

    def test_chunks(self):
        m = ChunkManager(1)
        for i in reversed(range(256)):
            d = p.generate_synthetic_chunk(i)
            self.assertTrue(m.on_chunk_received(i, p.chunk_digest(d), d, 1))
        self.assertTrue(m.is_complete())
        self.assertFalse(m.on_chunk_received(0, p.chunk_digest(d), d, 1))
        self.assertFalse(m.on_chunk_received(0, b"", d, 1))
        self.assertEqual((m.duplicate_chunk_count, m.corrupt_chunk_count), (1, 1))

    def test_retry(self):
        m = ChunkManager(2)
        with patch("client.time.monotonic", side_effect=[0, .499, .5]):
            m.mark_in_flight(4, 2)
            self.assertFalse(m.expire_timed_out())
            self.assertEqual(m.expire_timed_out()[0].chunk_id, 4)
            self.assertEqual(m.last_failed_peer[4], 2)


if __name__ == "__main__":
    unittest.main()
