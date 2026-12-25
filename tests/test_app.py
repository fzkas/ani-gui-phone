import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import bridge, server, store, stream, updates  # noqa: E402
from errors import BadRequest, UserError  # noqa: E402

LINK = {"height": 1080, "server": "a", "url": "https://x.com/v/1.m3u8", "referer": "https://r/",
        "origin": "https://r", "hls": True, "audio": "https://x.com/a.m3u8", "sub": ""}


class Bridge(unittest.TestCase):
    def test_script_is_cut_at_the_marker(self):
        s = bridge.build_script("setup\n# searching\nmenu", "mine")
        self.assertNotIn("menu", s)
        self.assertRaises(UserError, bridge.build_script, "other", "mine")

    def test_results(self):
        got = bridge.parse_results("21:a_-b:21\tONE PIECE\n9:x:\tNo mal\n../x:a:\tBad\n5:a:\t\njunk")
        self.assertEqual([a["al"] for a in got], ["21", "9"])

    def test_links_and_ranking(self):
        links = bridge.parse_links(
            "2160p a >https://x/1|r|o|1||s\n1080p b >https://x/2|r|o|1||\n"
            "1080p c >https://x/3|r|o|1|au|s\n720p d >https://x/4|r|o|0||s\n"
            "default e >http://x/5|r|o|1||\nbroken")
        order = lambda q: "".join(l["server"] for l in bridge.rank(links, q))
        self.assertEqual(order("best"), "acbd")
        self.assertEqual(order("1080"), "cbda")
        self.assertEqual(order("480"), "dcba")

    def test_last_line(self):
        self.assertEqual(bridge.last_line("\x1b[2K\r\x1b[1;31mOops\x1b[0m\n\x1b8"), "Oops")


class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        os.environ["XDG_STATE_HOME"] = self.dir.name
        os.environ.pop("ANI_CLI_HIST_DIR", None)
        self.hist = Path(self.dir.name) / "ani-cli/ani-hsts"
        self.hist.parent.mkdir()

    def test_half_watched_then_watched(self):
        self.hist.write_text("4\tal:1\tOne\n7\tal:2\tTwo\n")
        store.save_progress("1", "One", "5", 500, 1000, "playing")
        got = [(c["al"], c["ep"], bool(c["progress"])) for c in store.continue_watching()]
        self.assertEqual(got, [("1", "5", True), ("2", "7", False)])
        state = store.show_state("1", ["3", "4", "5", "6"])
        self.assertEqual(state["next"], "5")
        self.assertEqual([e["seen"] for e in state["episodes"]], [True, True, False, False])
        self.assertEqual(state["episodes"][2]["start"], 497)
        # Crossing the line counts once.
        self.assertFalse(store.newly_watched("1", "5", 700, 1000))
        self.assertTrue(store.newly_watched("1", "5", 900, 1000))
        store.save_progress("1", "One", "5", 900, 1000, "playing")
        self.assertFalse(store.newly_watched("1", "5", 1000, 1000))

    def test_history_is_retried_after_a_failure(self):
        calls = []

        def mark(*args):
            calls.append(args)
            if len(calls) == 1:
                raise UserError("no")
        self.addCleanup(setattr, bridge, "mark_watched", bridge.mark_watched)
        bridge.mark_watched = mark
        report = {"al": "1", "id": "1:x:1", "title": "One", "ep": "2", "pos": 95, "dur": 100}
        self.assertRaises(UserError, server.api_progress, report)
        for _ in range(2):
            server.api_progress(report)
        self.assertEqual(calls, [("1:x:1", "One", "2")] * 2)

    def test_next(self):
        nxt = lambda ep, p: store.next_episode(["1", "2"], {"ep": ep, "progress": p})
        self.assertEqual([nxt("1", None), nxt("1", {}), nxt("2", None), nxt("9", None)],
                         ["2", "2", "2", "1"])
        self.assertEqual(nxt("1", {"pos": 1}), "1")
        self.assertIsNone(store.next_episode([], None))

    def test_remove_keeps_other_lines(self):
        self.hist.write_text("3\tal:21\tA\nodd\n1\tal:215:old\tB\n")
        store.save_progress("21", "A", "4", 100, 1000, "playing")
        store.remove_show("21")
        self.assertEqual(self.hist.read_text(), "odd\n1\tal:215:old\tB\n")
        self.assertEqual(store.show_progress("21"), {})


class Stream(unittest.TestCase):
    def test_addresses_are_signed_and_public(self):
        sid = stream.add(LINK)
        _, _, s, sig, enc = stream.local(sid, "https://x.com/1.ts").split("/")
        self.assertEqual(stream.resolve(s, sig, enc), "https://x.com/1.ts")
        self.assertRaises(KeyError, stream.resolve, s, "0" * 20, enc)
        for bad in ("http://x.com/", "https://localhost/", "https://127.0.0.1/",
                    "https://192.168.1.1/", "https://[::1]/", "file:///etc/passwd", "https://router/"):
            self.assertFalse(stream.allowed(bad), bad)

    def test_playlists(self):
        sid = stream.add(LINK)
        out = stream.rewrite(sid, '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="k.bin"\n#EXTINF:6,\nseg.jpg\n',
                             "https://x.com/v/1.m3u8")
        self.assertIn(f'URI="{stream.local(sid, "https://x.com/v/k.bin")}"', out)
        self.assertIn("\n" + stream.local(sid, "https://x.com/v/seg.jpg") + "\n", out)
        self.assertIn('AUDIO="a"', stream.master(sid))

    def test_ass(self):
        head = ("[Script Info]\n[V4+ Styles]\nFormat: Name, Alignment\nStyle: Top,8\n[Events]\n"
                "Format: Layer, Start, End, Style, Text\n")
        vtt = stream.ass_to_vtt(head + "Dialogue: 0,0:01:02.50,0:01:04.00,D,{\\i1}Hi, <you>\\Nthere\n"
                                "Dialogue: 1,0:01:02.50,0:01:04.00,D,Hi, <you>\\Nthere\n"
                                "Dialogue: 0,0:00:01.00,0:00:02.00,Top,Sign\n"
                                "Dialogue: 0,0:00:01.00,0:00:02.00,D,{\\p1}m 0 0 l 1 1\n")
        self.assertEqual(vtt, "WEBVTT\n\n00:00:01.000 --> 00:00:02.000 line:5%\nSign\n\n"
                              "00:01:02.500 --> 00:01:04.000\nHi, &lt;you&gt;\nthere\n")


class Requests(unittest.TestCase):
    def test_shows_are_checked(self):
        ok = {"al": "21", "title": "A", "id": "21:x_-:21"}
        self.assertEqual(server.show_of(ok), ok)
        for bad in ({"al": "../x"}, {"title": "a\nb"}, {"id": "22:x:1"}, {"id": "21:$(x):1"}, {"al": 21}):
            self.assertRaises(BadRequest, server.show_of, {**ok, **bad})
        for bad in ("5", None, -1, float("nan"), float("inf")):
            self.assertRaises(BadRequest, server.seconds_of, {"pos": bad}, "pos")


class Updates(unittest.TestCase):
    def check(self, answer):
        self.addCleanup(setattr, updates, "_get", updates._get)
        updates._get = lambda path: answer
        return updates.check()

    def test_only_newer_versions_count(self):
        body = b'{"version": "%s", "sha256": "x", "notes": ""}'
        for version, newer in ((b"0.9.9", False), (updates.VERSION.encode(), False), (b"1.10.0", True)):
            self.assertEqual(self.check(body % version)["available"], newer, version)

    def test_damaged_information(self):
        for bad in (b"<html>", b"[]", b"{}", b'{"version": "../1", "sha256": "", "notes": ""}'):
            self.assertRaises(UserError, self.check, bad)


if __name__ == "__main__":
    unittest.main()
