"""T3.15: a second brapi key takes over when the first is refused.

No network: `get` is a stub that answers per key, read from the
Authorization header, exactly as brapi tells keys apart.
"""
import json
import unittest
from pathlib import Path

from server import providers_brapi
from server.providers_brapi import KeyRing, tokens_from
from server.upstream import UpstreamError

QUOTE = json.loads((Path(__file__).resolve().parent / "fixtures" / "brapi_quote_v2.json")
                   .read_text(encoding="utf-8"))


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def per_key(answers, seen):
    """A `get` whose answer depends on the key: a status refuses, a dict answers."""
    def get(url, headers=None, timeout=None):
        key = (headers or {}).get("Authorization", "").removeprefix("Bearer ")
        seen.append(key)
        answer = answers[key]
        if isinstance(answer, int):
            raise UpstreamError(f"HTTP {answer} from {url}: refused", status=answer)
        return answer
    return get


class TokensFromTests(unittest.TestCase):
    def test_one_string_is_one_key(self):
        self.assertEqual(tokens_from("abc"), ("abc",))

    def test_a_list_keeps_its_order(self):
        self.assertEqual(tokens_from(["main", "spare"]), ("main", "spare"))

    def test_empty_and_junk_are_dropped(self):
        self.assertEqual(tokens_from(["", "  ", "x", 7, None]), ("x",))
        for value in ("", None, 7, {}, []):
            self.assertEqual(tokens_from(value), ())


class KeyRingTests(unittest.TestCase):
    def test_a_refused_primary_hands_over_to_the_spare(self):
        for status in sorted(providers_brapi.KEY_REFUSED_STATUSES):
            seen = []
            ring = KeyRing(["main", "spare"], Clock(), log=lambda line: None)
            rows = providers_brapi.load(["PETR4"], token=ring,
                                        get=per_key({"main": status, "spare": QUOTE}, seen))
            self.assertTrue(rows, status)
            self.assertEqual(seen, ["main", "spare"], status)

    def test_the_switch_sticks_until_the_retry(self):
        # The clock moves between the sticky calls on purpose: a ring that
        # re-stamped the switch on every success on the spare would never
        # retry the primary while refreshes kept coming (found by review).
        clock, seen = Clock(), []
        ring = KeyRing(["main", "spare"], clock, retry_s=100, log=lambda line: None)
        get = per_key({"main": 429, "spare": QUOTE}, seen)
        providers_brapi.load(["PETR4"], token=ring, get=get)
        for _ in range(3):
            clock.now += 30
            providers_brapi.load(["PETR4"], token=ring, get=get)
        self.assertEqual(seen, ["main", "spare", "spare", "spare", "spare"])
        clock.now += 10  # 100 s after the refusal
        providers_brapi.load(["PETR4"], token=ring, get=get)
        self.assertEqual(seen[5:], ["main", "spare"])

    def test_a_recovered_primary_answers_when_the_spare_is_refused(self):
        clock, seen = Clock(), []
        answers = {"main": 429, "spare": QUOTE}
        ring = KeyRing(["main", "spare"], clock, retry_s=100, log=lambda line: None)
        providers_brapi.load(["PETR4"], token=ring, get=per_key(answers, seen))
        clock.now += 100
        answers.update(main=QUOTE, spare=429)
        self.assertTrue(providers_brapi.load(["PETR4"], token=ring, get=per_key(answers, seen)))
        self.assertEqual(seen, ["main", "spare", "main"])

    def test_every_key_refused_asks_nothing_until_one_is_due(self):
        # Found by review: without this, a ring with both keys spent cost
        # keys x tickers requests and as many log lines every refresh.
        clock, seen, lines = Clock(), [], []
        ring = KeyRing(["main", "spare"], clock, retry_s=100, log=lines.append)
        get = per_key({"main": 429, "spare": 429}, seen)
        for _ in range(3):
            with self.assertRaises(UpstreamError):
                providers_brapi.load(["PETR4", "SEER3", "TAEE11"], token=ring, get=get)
            clock.now += 30
        self.assertEqual(seen, ["main", "spare"])
        self.assertEqual(len(lines), 2)
        clock.now += 10
        with self.assertRaises(UpstreamError):
            providers_brapi.load(["PETR4"], token=ring, get=get)
        self.assertEqual(seen[2:], ["main", "spare"])

    def test_a_failure_that_is_not_the_key_does_not_switch(self):
        # A timeout, a 5xx or a 400 would fail on any key; spending the spare
        # on them would only spend it.
        for status in (None, 400, 404, 500, 503):
            seen = []
            ring = KeyRing(["main", "spare"], Clock(), log=lambda line: None)
            with self.assertRaises(UpstreamError):
                providers_brapi.load(["PETR4"], token=ring,
                                     get=per_key({"main": status or 0, "spare": QUOTE}, seen))
            self.assertEqual(seen, ["main"], status)
            self.assertEqual(ring.refused_at, [None, None], status)

    def test_every_key_refused_raises_so_the_market_goes_stale(self):
        seen = []
        ring = KeyRing(["main", "spare"], Clock(), log=lambda line: None)
        with self.assertRaises(UpstreamError):
            providers_brapi.load(["PETR4"], token=ring,
                                 get=per_key({"main": 429, "spare": 429}, seen))
        self.assertEqual(seen, ["main", "spare"])

    def test_history_uses_the_ring_too(self):
        seen = []
        ring = KeyRing(["main", "spare"], Clock(), log=lambda line: None)
        history = {"results": [{"symbol": "PETR4", "historicalDataPrice": [
            {"date": 1, "close": 10.0}, {"date": 2, "close": 11.0}]}]}
        out = providers_brapi.load_history(["PETR4"], token=ring,
                                           get=per_key({"main": 402, "spare": history}, seen))
        self.assertEqual(out, {"PETR4": [10.0, 11.0]})
        self.assertEqual(seen, ["main", "spare"])

    def test_the_log_names_positions_never_keys(self):
        lines = []
        ring = KeyRing(["s3cr3t-main", "s3cr3t-spare"], Clock(), log=lines.append)
        providers_brapi.load(["PETR4"], token=ring,
                             get=per_key({"s3cr3t-main": 429, "s3cr3t-spare": QUOTE}, []))
        self.assertEqual(lines, ["brapi: key 1 of 2 refused (HTTP 429)",
                                 "brapi: using key 2 of 2"])

    def test_no_keys_sends_no_header(self):
        seen = []
        ring = KeyRing("", Clock())
        self.assertFalse(ring)
        providers_brapi.load(["PETR4"], token=ring, get=per_key({"": QUOTE}, seen))
        self.assertEqual(seen, [""])

    def test_a_plain_string_still_works(self):
        seen = []
        providers_brapi.load(["PETR4"], token="main", get=per_key({"main": QUOTE}, seen))
        self.assertEqual(seen, ["main"])


class UpstreamStatusTests(unittest.TestCase):
    def test_status_defaults_to_none(self):
        self.assertIsNone(UpstreamError("timeout").status)


if __name__ == "__main__":
    unittest.main()
