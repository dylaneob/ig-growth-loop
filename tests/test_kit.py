"""Runs the whole kit against a pretend Instagram on this computer. Nothing reaches the internet.
   python3 tests/test_kit.py"""
import contextlib
import datetime as dt
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(tempfile.mkdtemp(prefix="ig-test-"))
os.environ.update(IG_GROWTH_HOME=str(HOME), IG_GROWTH_QUIET="1")
sys.path.insert(0, str(ROOT / "skills" / "ig-growth" / "scripts"))
sys.dont_write_bytecode = True
import ig
import post

KEY = "SECRETKEY123"
TODAY = dt.date.today()


class Fake:
    """What the pretend Instagram remembers."""
    media, containers, calls, lose_answer, refuse = [], {}, [], False, None


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def answer(self, body, code=200):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q, p = dict(urllib.parse.parse_qsl(u.query)), u.path.strip("/")
        Fake.calls.append(("GET", p))
        if p == "me":
            return self.answer({"user_id": "1", "username": "test"})
        if p in ("me/media", "1/media"):
            start = int(q.get("after", 0))
            page = {"data": Fake.media[start:start + 50]}
            if start + 50 < len(Fake.media):
                page["paging"] = {"next": f"{ig.API}/me/media?after={start + 50}&access_token={KEY}"}
            return self.answer(page)
        if p.endswith("/insights"):
            m = next(x for x in Fake.media if x["id"] == p.split("/")[0])
            return self.answer({"data": [{"name": k, "values": [{"value": m["_n"].get(k, 0)}]} for k in q["metric"].split(",")]})
        if p in Fake.containers:
            return self.answer({"status_code": Fake.containers[p]["status"]})
        m = next((x for x in Fake.media if x["id"] == p), None)
        return self.answer(m) if m else self.answer({"error": {"message": "unknown " + p}}, 400)

    def do_POST(self):
        q = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        p = self.path.strip("/")
        Fake.calls.append(("POST", p, q))
        if Fake.refuse:
            return self.answer({"error": {"message": f"{Fake.refuse} token={KEY}"}}, 400)
        if p == "1/media":
            cid = f"c{len(Fake.containers) + 1}"
            Fake.containers[cid] = dict(q, status="FINISHED")
            return self.answer({"id": cid})
        c = Fake.containers[q["creation_id"]]
        c["status"], mid = "PUBLISHED", f"m{len(Fake.calls)}"
        Fake.media.insert(0, dict(id=mid, shortcode=f"NEW{len(Fake.media):08d}", permalink=f"https://www.instagram.com/reel/NEW{len(Fake.media):08d}/", caption=c["caption"],
                                  timestamp=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000"), media_product_type="REELS", media_type="VIDEO",
                                  is_shared_to_feed="trial_params" not in c, _n={}))
        if Fake.lose_answer:
            return self.answer({}, 500)
        self.answer({"id": mid})


def add(code, days_ago, reach, caption, shared=True):
    t = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_ago)
    Fake.media.append(dict(id="i" + code, shortcode=code, permalink=f"https://www.instagram.com/reel/{code}/", caption=caption, timestamp=t.strftime("%Y-%m-%dT%H:%M:%S+0000"),
                           media_product_type="REELS", media_type="VIDEO", is_shared_to_feed=shared, _n=dict(reach=reach, views=reach * 1.4, reels_skip_rate=40)))


def run(f, *a):
    """What a command printed, also when it stopped with a message."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            f(*a)
        except SystemExit as e:
            out.write(f"\nSTOP {e.code}")
    return out.getvalue()


def cli(*a):
    return run(ig.main, list(a))


def poster(*a):
    old, sys.argv = sys.argv, ["post.py", *a]
    try:
        return run(post.main)
    finally:
        sys.argv = old


class Kit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        ig.API = f"http://127.0.0.1:{cls.server.server_port}"
        ig.time.sleep = post.time.sleep = lambda s: None
        post.serve = lambda files: ([f"https://example.test/{f.name}" for f in files], lambda: None)
        # 8 ordinary reels in every 30 days, and a few that matter
        words = ["lamp", "river", "stone", "cloud", "tiger", "bread", "paper", "violin", "garden", "rocket"]
        for m in range(1, 8):
            for i in range(8):
                add(f"ORD{m}{i}xxxxxx", 30 * m + i, 1000 + i, " ".join(f"{w}{m}{i}" for w in words))
        add("HITxxxxxxxx", 150, 3000, "how to make the best soup in the world with one pot tonight")
        add("FADEDxxxxxx", 210, 4000, "my dog learned to open the fridge and this is what he took")
        add("FADEDAGAINx", 120, 500, "my dog learned to open the fridge and this is what he took")
        add("RECENTxxxxx", 45, 5000, "the one stretch that fixed my back after ten years at a desk")
        add("WEAKxxxxxxx", 140, 1100, "a walk by the sea with nothing much to say about it at all")
        add("TRIALxxxxxx", 100, 300, "a small test nobody saw about folding shirts quickly", shared=False)
        Fake.media.sort(key=lambda x: x["timestamp"], reverse=True)
        HOME.mkdir(exist_ok=True)
        (HOME / "token.txt").write_text(KEY)
        cls.first, cls.start = cli("pull"), list(Fake.media)
        cls.video = HOME / "clip.mp4"
        cls.film = bool(shutil.which("ffmpeg"))
        if cls.film:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=540x960:r=30:d=4", "-f", "lavfi", "-i", "sine=d=4", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(cls.video)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        shutil.rmtree(HOME, ignore_errors=True)

    def setUp(self):
        Fake.lose_answer, Fake.refuse, Fake.media = False, None, list(self.start)
        post.QUEUE.unlink(missing_ok=True)
        c = ig.db()
        c.execute("delete from booked")
        c.commit()

    def line(self, caption="hello", minutes=1, *more):
        """Put the clip in line and give it an approved, due time."""
        cap = HOME / "cap.txt"
        cap.write_text(caption)
        t = (dt.datetime.now() + dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        out = poster("add", str(self.video), "--at", t, "--caption-file", str(cap), *more)
        q = post.load()
        if q:
            q[-1]["at"] = (dt.datetime.now() - dt.timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")
            post.save(q)
        return out

    def yes(self):
        q = post.load()
        q[-1].update(status="approved", said="yes")
        post.save(q)

    # ---------- the numbers ----------
    def test_pull_reads_every_page_and_hides_the_key(self):
        self.assertIn(f"{len(self.start)} posts listed", self.first)
        self.assertNotIn(KEY, self.first)
        if os.name != "nt":
            self.assertEqual((HOME / "token.txt").stat().st_mode & 0o777, 0o600)

    def test_repost_rules(self):
        cli("copy", "FADEDAGAINx", "FADEDxxxxxx")
        self.assertIn("yes, it earned it", cli("check", "HITxxxxxxxx"))
        self.assertIn("it faded", cli("check", "FADEDxxxxxx"))
        self.assertIn("last out", cli("check", "RECENTxxxxx"))
        self.assertIn("the bar is 1.5x", cli("check", "WEAKxxxxxxx"))
        self.assertIn("no settled feed run", cli("check", "TRIALxxxxxx"))
        out = cli("repost")
        self.assertIn("HITxxxxxxxx", out)
        for k in ("FADED", "RECENT", "WEAK", "TRIALx", "ORD"):
            self.assertNotIn(k, out)

    def test_no_list(self):
        cli("no", "HITxxxxxxxx", "old price in it")
        self.assertIn("old price in it", cli("check", "HITxxxxxxxx"))
        cli("no", "HITxxxxxxxx", "off")
        self.assertIn("yes, it earned it", cli("check", "HITxxxxxxxx"))

    def test_booking_blocks_a_second_run(self):
        d = str(TODAY + dt.timedelta(3))
        self.assertIn("booked for", cli("book", "HITxxxxxxxx", d))
        self.assertIn("already booked", cli("check", "HITxxxxxxxx", "--date", str(TODAY + dt.timedelta(20))))
        self.assertNotIn("HIT", cli("day", "3", "--date", str(TODAY + dt.timedelta(10))))

    def test_copies_are_found(self):
        cli("copy", "FADEDAGAINx", "FADEDxxxxxx")
        c = ig.db()
        c.execute("update tag set copy_of=null where code='FADEDAGAINx'")
        c.commit()
        out = cli("copies")
        self.assertIn("copy FADEDAGAINx FADEDxxxxxx", out)
        self.assertIn("1 pairs", out)

    def test_a_shared_sign_off_is_not_a_copy(self):
        end = " comment ready below and i will help you start your plan this week"
        c = ig.db()
        for k, t in (("SIGNOFF1xxx", "short one"), ("SIGNOFF2xxx", "a completely different and much longer story about how the old boat was found under the snow in march")):
            c.execute("insert into post values (?,?,?,?,?,?,?)", (k, None, "REEL", ig.now().isoformat(), t + end, 1, "api"))
        c.commit()
        out = cli("copies")
        c.execute("delete from post where code like 'SIGNOFF%'")
        c.commit()
        self.assertNotIn("SIGNOFF", out)

    def test_oldest_day(self):
        cli("oldest", str(TODAY - dt.timedelta(149)))
        self.assertIn("first posted before", cli("check", "HITxxxxxxxx"))
        cli("oldest", "off")
        self.assertIn("yes, it earned it", cli("check", "HITxxxxxxxx"))

    def test_even_times(self):
        out = cli("day", "5", "09:00", "19:00")
        for t in ("09:00", "11:30", "14:00", "16:30", "19:00"):
            self.assertIn(t, out)
        self.assertIn("OPEN", out)

    def test_follow_rates(self):
        cli("kind", "soup", "HITxxxxxxxx", "RECENTxxxxx")
        cli("follows", "HITxxxxxxxx", "30")
        cli("follows", "RECENTxxxxx", "5")
        r = next(x for x in ig.rates(ig.Bank(), TODAY - dt.timedelta(200)) if x["kind"] == "soup")
        self.assertAlmostEqual(r["rate"], 1000 * 35 / 8000)
        self.assertAlmostEqual(r["rest"], 1000 * 5 / 5000)

    def test_export_file(self):
        f = HOME / "export.csv"
        f.write_text('\ufeff"Post ID","Account ID","Account username","Account name",Description,"Duration (sec)","Publish time",Permalink,"Post type","Data comment",Date,Views,Reach,Likes,Shares,Follows,Comments,Saves\n'
                     '1,2,me,Me,"soup, again",30,"01/15/2026 09:00",https://www.instagram.com/reel/EXPORTxxxxx/,"IG reel",,Lifetime,"1,500",1200,9,1,7,2,3\n'
                     '2,2,me,Me,story,5,"01/15/2026 09:00",https://www.instagram.com/stories/x/1/,"IG story",,Lifetime,5,5,0,0,0,0,0\n', encoding="utf-8")
        self.assertIn("1 with a follower number", cli("import", str(f)))
        c = ig.db()
        self.assertEqual(c.execute("select posted from post where code='EXPORTxxxxx'").fetchone()[0], "2026-01-15T17:00:00+00:00")
        self.assertEqual(c.execute("select n from follows where code='EXPORTxxxxx'").fetchone()[0], 7)
        self.assertEqual(ig.pacific(dt.datetime(2026, 7, 1, 9)).hour, 16)
        for t in ("post", "snap", "follows"):
            c.execute(f"delete from {t} where code='EXPORTxxxxx'")
        c.commit()

    def test_bar_moves_only_on_proof(self):
        B = lambda n, ok: [dict(name="1.5x to 2x", lo=1.5, n=n, ok=ok), dict(name="1.25x to 1.5x", lo=1.25, n=0, ok=0)]
        s = {"bar": 1.5, "bar_moved": None}
        self.assertIn("stays", ig.move_bar(s, B(11, 0), TODAY))
        self.assertIn("UP to 2.0", ig.move_bar(s, B(12, 4), TODAY))
        self.assertIn("stays", ig.move_bar(s, [dict(name="2x to 3x", lo=2, n=40, ok=0)], TODAY))

    def test_every_command_answers(self):
        for a in (["start"], ["label"], ["copies"], ["follows"], ["audit"], ["repost"], ["trials"], ["learn"], ["today"], ["help"]):
            out = cli(*a)
            self.assertNotIn("Traceback", out)
            self.assertTrue(out.strip(), a)
            self.assertNotIn(KEY, out)
        self.assertIn("needs more", cli("copy", "x"))
        self.assertIn("not on file", cli("check", "NOSUCHCODEx"))

    # ---------- the poster ----------
    def sent(self):
        return sum(c[0] == "POST" and c[1] == "1/media_publish" for c in Fake.calls)

    def test_nothing_goes_out_without_a_yes(self):
        if not self.film: self.skipTest("no ffmpeg")
        n = self.sent()
        self.assertIn("waiting for your yes", self.line("no yes yet"))
        poster("run")
        self.assertEqual(self.sent(), n)
        self.assertIn("your own words", poster("approve", "P1", "--said", " "))

    def test_a_yes_goes_out_once(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.line("goes out once")
        self.yes()
        n = self.sent()
        self.assertIn("P1 is up", poster("run"))
        poster("run")
        self.assertEqual(self.sent(), n + 1)
        c = list(Fake.containers.values())[-1]
        self.assertEqual((c["share_to_feed"], c["media_type"]), ("true", "REELS"))
        self.assertNotIn("trial_params", c)

    def test_trial(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.line("a trial", 1, "--trial")
        self.yes()
        poster("run")
        self.assertIn("MANUAL", list(Fake.containers.values())[-1]["trial_params"])
        code = ig.code_of(post.load()[-1]["link"])
        self.assertEqual(ig.db().execute("select place from tag where code=?", (code,)).fetchone()[0], "trial")

    def test_a_lost_answer_never_posts_twice(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.line("lost answer")
        self.yes()
        n, Fake.lose_answer = self.sent(), True
        self.assertIn("P1 is up", poster("run"))
        poster("run")
        self.assertEqual(self.sent(), n + 1)

    def test_a_changed_file_needs_a_new_yes(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.line("changed later")
        self.yes()
        q = post.load()
        q[-1]["caption"] = "something you never saw"
        post.save(q)
        n = self.sent()
        self.assertIn("changed after your yes", poster("run"))
        self.assertEqual(self.sent(), n)

    def test_too_late_waits(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.line("hours late", 200)
        self.yes()
        n = self.sent()
        self.assertIn("missed their time", poster("run"))
        self.assertEqual((self.sent(), post.load()[-1]["status"]), (n, "missed"))
        t = (dt.datetime.now() + dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        self.assertIn("waiting for your yes", poster("move", "P1", t))      # a new time needs a new yes
        self.assertIn("approved", poster("approve", "P1", "--said", "yes"))
        self.assertIn("waiting for your yes", poster("move", "P1", t))
        self.assertNotIn("said", post.load()[-1])

    def test_feed_posts_keep_their_distance(self):
        if not self.film: self.skipTest("no ffmpeg")
        for t in ("first of two", "second of two"):
            self.line(t)
            self.yes()
            with open(self.video, "ab") as f:      # another file, so it is not taken for a repeat
                f.write(b"\0")
        n = self.sent()
        poster("run")
        poster("run")
        self.assertEqual(self.sent(), n + 1)

    def test_it_waits_when_you_posted_by_hand(self):
        if not self.film: self.skipTest("no ffmpeg")
        add("BYHANDxxxxx", 0.005, 10, "posted by hand")
        Fake.media.insert(0, Fake.media.pop())
        self.line("after a hand post")
        self.yes()
        n = self.sent()
        self.assertIn("you posted by hand", poster("run"))
        self.assertEqual(self.sent(), n)

    def test_a_repost_must_have_earned_it(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.assertIn("has not earned it", self.line("weak again", 1, "--copy-of", "WEAKxxxxxxx"))
        self.assertEqual(post.load(), [])
        self.assertIn("in line", self.line("strong again", 1, "--copy-of", "HITxxxxxxxx"))
        self.assertIn("already booked", cli("check", "HITxxxxxxxx"))      # waiting in line counts as taken

    def test_a_no_from_instagram_hides_the_key(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.line("refused")
        self.yes()
        Fake.refuse = "bad thing"
        out = poster("run")
        self.assertIn("did not go out", out)
        self.assertNotIn(KEY, out)
        self.assertNotIn(KEY, post.QUEUE.read_text())
        self.assertFalse((HOME / "poster.pid").exists())

    def test_taken_out_while_it_uploads(self):
        if not self.film: self.skipTest("no ffmpeg")
        n, real = self.sent(), post.upload
        later = (dt.datetime.now() + dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        for i, (act, end) in enumerate(((("remove", "P1"), "removed"), (("move", "P2", later), "waiting for your yes")), 1):
            self.line(f"changed my mind {i}")
            self.yes()
            post.upload = lambda *a: (poster(*act), real(*a))[1]
            try:
                self.assertIn("you took it out or moved it", poster("run"))
            finally:
                post.upload = real
            self.assertEqual((self.sent(), post.load()[-1]["status"]), (n, end))
            self.assertFalse({"cid", "sent", "tries"} & set(post.load()[-1]) - ({"cid"} if act[0] == "remove" else set()))      # a moved post is sent afresh

    def test_two_runs_at_once_post_once(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.line("two at once")
        self.yes()
        n, real = self.sent(), post.upload

        def second(*a):
            post.upload = real
            (HOME / "poster.pid").unlink()               # as if both had looked before either wrote it
            poster("run")
            return real(*a)
        post.upload = second
        self.assertIn("another run", poster("run"))
        self.assertEqual((self.sent(), post.load()[-1]["status"]), (n + 1, "posted"))

    def test_public_but_slow_to_show(self):
        """The answer is lost and Instagram still says not public. It is not uploaded again or moved."""
        if not self.film: self.skipTest("no ffmpeg")
        self.no_answer("slow to show")
        self.assertIn("may be public", poster("move", "P1", (dt.datetime.now() + dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M")))
        n, c = self.sent(), len(Fake.containers)
        self.assertIn("P1 is up", poster("run"))
        self.assertEqual((self.sent(), len(Fake.containers)), (n, c))

    def no_answer(self, caption):
        self.line(caption)
        self.yes()
        real, Fake.lose_answer = post.went_out, True
        post.went_out = lambda *a: None
        try:
            self.assertIn("tried again", poster("run"))
        finally:
            post.went_out, Fake.lose_answer = real, False

    def test_never_shown_is_not_sent_hours_later(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.no_answer("lost for hours")
        q = post.load()
        q[-1]["at"] = (dt.datetime.now() - dt.timedelta(hours=20)).strftime("%Y-%m-%d %H:%M")
        post.save(q)
        Fake.containers[q[-1]["cid"]]["status"] = "FINISHED"       # it never became public
        n = self.sent()
        self.assertIn("its time passed", poster("run"))
        self.assertEqual((self.sent(), post.load()[-1]["status"]), (n, "failed"))
        poster("run")
        self.assertEqual(self.sent(), n)

    def test_you_can_stop_one_that_waits_for_an_answer(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.no_answer("stop it")
        Fake.containers[post.load()[-1]["cid"]]["status"] = "FINISHED"
        n = self.sent()
        self.assertIn("look at your profile", poster("remove", "P1"))
        poster("run")
        self.assertEqual((self.sent(), post.load()[-1]["status"]), (n, "removed"))

    def test_the_same_file_again_needs_its_code(self):
        if not self.film: self.skipTest("no ffmpeg")
        self.line("the first time")
        self.assertIn("this same file is P1", self.line("a new caption"))
        self.assertEqual(len(post.load()), 1)

    def test_trials_keep_the_no_list_and_the_oldest_day(self):
        cli("no", "HITxxxxxxxx", "said no")
        self.assertIn("trial on " + str(TODAY) + ": NO, on your no list", cli("check", "HITxxxxxxxx"))
        self.assertIn("not booked", cli("book", "HITxxxxxxxx", str(TODAY), "trial"))
        cli("no", "HITxxxxxxxx", "off")
        cli("oldest", str(TODAY - dt.timedelta(149)))
        self.assertIn("not booked", cli("book", "HITxxxxxxxx", str(TODAY), "trial"))
        if self.film:
            self.assertIn("has not earned it", self.line("old one", 1, "--trial", "--copy-of", "HITxxxxxxxx"))
        cli("oldest", "off")

    def test_carousel(self):
        if not self.film: self.skipTest("no ffmpeg")
        d = HOME / "slides"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir()
        for i in (1, 2, 3):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=540x675:d=1", "-frames:v", "1", str(d / f"0{i}.jpg")], check=True)
        old, self.video = self.video, d
        try:
            self.assertIn("in line", self.line("three slides"))
        finally:
            type(self).video = old
            del self.video
        self.yes()
        self.assertIn("P1 is up", poster("run"))
        c = list(Fake.containers.values())[-1]
        self.assertEqual((c["media_type"], len(c["children"].split(","))), ("CAROUSEL", 3))

    def test_schedule_is_valid(self):
        import plistlib
        for j in post.jobs().values():
            self.assertEqual(plistlib.loads(plistlib.dumps(j))["Label"], j["Label"])


if __name__ == "__main__":
    unittest.main(verbosity=1, warnings="ignore")
