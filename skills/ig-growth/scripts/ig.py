#!/usr/bin/env python3
"""ig.py: read your own Instagram numbers, find what brings followers, and decide what has earned another run.

Python 3.9 or newer, nothing to install. It only reads from Instagram: it never posts, deletes, comments or messages.
Everything is kept in ~/ig-growth (set IG_GROWTH_HOME to use another folder).

Get the numbers in
  start                          make the folder and say what is still missing
  import FILE [FILE ...]         load a content export (CSV) from Meta Business Suite
  pull [--days 30] [--all]       load from the Instagram API (needs a key in token.txt, see references/setup.md)

Tell it what each reel is
  label [--n 40]                 reels that have no kind yet, with their captions
  kind "KIND" CODE [CODE ...]    set the kind ("recipes", "client stories", "reactions" ...)
  copies                         pairs that look like the same video posted twice
  copy NEW OLD | copy NEW none   say that NEW is a repost of OLD, or that it is not
  trial CODE ... | feed CODE ... correct where a reel went out
  follows [--n 30]               reels whose follower number is missing, with the page that shows it
  follows CODE N [REACH]         write a follower number down
  no CODE "why"                  never repost this one ("no CODE off" takes that back)
  oldest DATE                    never repost anything first posted before this day ("oldest off" takes that back)

Decide
  audit [--days 84]              what went out, what turned into followers, whether reposts work for you
  repost [--n 20] [--date D]     old reels that have earned another run on the feed
  trials [--n 20] [--date D]     reels worth sending out again as a trial reel
  check CODE [--date D]          one reel: may it go out, and why
  day N [START END] [--date D]   N evenly spaced times (09:00 to 19:00 if you give none), filled with what earned it
  book CODE DATE [trial]         remember a repost you scheduled ("book CODE off" forgets it)

Learn
  today                          how today's posts do against your own posts at the same age (needs the API)
  learn                          the daily step: scores last week, moves the bar when your data says so, writes LOG.md
"""
import csv
import datetime as dt
import io
import json
import os
import re
import sqlite3
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("IG_GROWTH_HOME") or Path.home() / "ig-growth").expanduser()
API = "https://graph.instagram.com/v23.0"
FEED_GAP = 84        # days before the same video goes on the feed again
TRIAL_GAP = 30       # days before a changed version goes out as a trial
SETTLED = 3          # a reel's reach is read from this many days old
START_BAR = 1.5      # a repost must have reached this many times its month's middle reel
LADDER = [1.25, 1.5, 2.0]
GOOD_FOLLOWS = 8     # a reel with this many follows is worth a trial whatever its reach
FEW = 5              # a group smaller than this is a lead, not a finding
METRICS = ["reach", "views", "saved", "shares", "likes", "comments"]


# ---------- storage ----------
def db():
    HOME.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(HOME / "data.sqlite")
    c.row_factory = sqlite3.Row
    c.executescript("""
      create table if not exists post (code text primary key, id text, type text, posted text, caption text, shared integer, source text);
      create table if not exists snap (code text, pulled text, age real, reach real, views real, saved real, shares real,
                                       likes real, comments real, skip real, primary key (code, pulled));
      create table if not exists tag  (code text primary key, kind text, copy_of text, place text, no text);
      create table if not exists follows (code text primary key, n real, reach real, age real, read text);
      create table if not exists booked (code text, day text, place text, primary key (code, day));
    """)
    return c


def settings():
    p = HOME / "settings.json"
    s = {"bar": START_BAR, "bar_moved": None, "oldest": None}
    if p.exists():
        s.update(json.loads(p.read_text(encoding="utf-8")))
    return s


def save_settings(s):
    write(HOME / "settings.json", json.dumps(s, indent=1))


def write(path, text, private=False):
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8")
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def now():
    return dt.datetime.now(dt.timezone.utc)


def when(s):
    return dt.datetime.fromisoformat(s)


def code_of(text):
    """The reel's code from a link or a bare code."""
    m = re.search(r"/(?:reel|reels|p|tv)/([\w-]+)", text or "")
    return (m[1] if m else (text or "").strip())[:11]


def tag(c, code, **kw):
    c.execute("insert or ignore into tag (code) values (?)", (code,))
    for k, v in kw.items():
        c.execute(f"update tag set {k}=? where code=?", (v, code))


def known(c, code):
    code = code_of(code)
    if not c.execute("select 1 from post where code=?", (code,)).fetchone():
        sys.exit(f"{code} is not on file. Run `pull` or `import` first, or check the code.")
    return code


# ---------- numbers in: the Business Suite export ----------
COLUMNS = {
    "link": ["permalink", "post link", "link"], "id": ["post id"], "posted": ["publish time", "publish date", "posted"],
    "caption": ["description", "caption", "title"], "type": ["post type", "type"], "views": ["views", "plays", "impressions"],
    "reach": ["reach"], "likes": ["likes", "reactions"], "shares": ["shares"], "comments": ["comments"], "saved": ["saves", "saved"],
    "follows": ["follows"],
}


def number(s):
    s = (s or "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def pacific(t):
    """The export writes its times in Pacific time wherever you live (checked on 2,800 posts against the API's clock)."""
    sunday = lambda month, nth: next(d for d in (dt.date(t.year, month, x) for x in range(1 + 7 * (nth - 1), 8 + 7 * (nth - 1))) if d.weekday() == 6)
    summer = sunday(3, 2) <= t.date() < sunday(11, 1)
    return (t + dt.timedelta(hours=7 if summer else 8)).replace(tzinfo=dt.timezone.utc)


def parse_time(s):
    s = (s or "").strip()
    for f in ("%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return pacific(dt.datetime.strptime(s, f))
        except ValueError:
            pass
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(dt.timezone.utc)
    except ValueError:
        return None


def cmd_import(files):
    if not files:
        sys.exit("give me the CSV file you downloaded from Meta Business Suite")
    c = db()
    for f in files:
        raw = Path(f).expanduser().read_bytes()
        text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")
        rows = csv.DictReader(io.StringIO(text))
        heads = {h.strip().lower(): h for h in rows.fieldnames or [] if h}
        col = {k: next((heads[n] for n in names if n in heads), None) for k, names in COLUMNS.items()}
        if not col["link"] or not col["posted"] or not col["reach"]:
            sys.exit(f"{f}: I need the columns Permalink, Publish time and Reach. This file has: {', '.join(heads.values())}")
        get = lambda r, k: r.get(col[k]) if col[k] else None
        read = dt.datetime.fromtimestamp(Path(f).expanduser().stat().st_mtime, dt.timezone.utc)
        n = skipped = with_follows = 0
        for r in rows:
            code, t = code_of(get(r, "link")), parse_time(get(r, "posted"))
            if not re.fullmatch(r"[\w-]{5,11}", code) or not t or number(get(r, "reach")) is None:
                skipped += 1
                continue
            kind = (get(r, "type") or "").lower()
            kind = "CAROUSEL" if "carousel" in kind else "IMAGE" if "image" in kind or "photo" in kind else "STORY" if "story" in kind else "REEL"
            if kind == "STORY":
                continue
            c.execute("insert into post values (?,?,?,?,?,?,?) on conflict(code) do update set caption=coalesce(excluded.caption, caption)",
                      (code, get(r, "id"), kind, t.isoformat(timespec="seconds"), get(r, "caption"), None, "export"))
            age = (read - when(c.execute("select posted from post where code=?", (code,)).fetchone()[0])).total_seconds() / 86400
            c.execute("insert or replace into snap values (?,?,?,?,?,?,?,?,?,?)",
                      [code, read.isoformat(timespec="minutes"), age] + [number(get(r, k)) for k in METRICS] + [None])
            if number(get(r, "follows")) is not None:
                set_follows(c, code, number(get(r, "follows")), number(get(r, "reach")), age, read)
                with_follows += 1
            n += 1
        c.commit()
        print(f"{Path(f).name}: {n} posts loaded, {with_follows} with a follower number" + (f", {skipped} rows skipped (no link, date or reach)" if skipped else ""))
        if not with_follows:
            print("  No follower numbers in this file. `follows` lists the reels to look up.")


def set_follows(c, code, n, reach, age, read):
    old = c.execute("select age from follows where code=?", (code,)).fetchone()
    if not old or old["age"] is None or age is None or age >= old["age"]:
        c.execute("insert or replace into follows values (?,?,?,?,?)", (code, n, reach, age, read.isoformat(timespec="minutes")))


# ---------- numbers in: the API ----------
def read_key():
    p = HOME / "token.txt"
    k = p.read_text(encoding="utf-8").strip() if p.exists() else ""
    if not k:
        sys.exit(f"No key yet. Put it in {p} yourself (references/setup.md, part 3), or use `import` with an export file instead.")
    if os.name != "nt":
        os.chmod(p, 0o600)
    return k


def call(path, key, **params):
    """GET from the API. Returns (data, error). The key is part of the address, so the address is never printed."""
    if path.startswith("http"):
        url = path
    else:
        url = f"{API}/{path}?" + urllib.parse.urlencode(dict(params, access_token=key))
    err = "no answer"
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.loads(r.read()), None
        except urllib.error.HTTPError as e:
            try:
                x = json.loads(e.read()).get("error", {})
            except ValueError:
                x = {}
            err = f"HTTP {e.code} {x.get('message', '')}".replace(key, "[key]")
            if e.code not in (429, 500, 502, 503) and x.get("code") not in (4, 17, 32, 613):
                return None, err
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            err = type(e).__name__
        time.sleep(5 * (attempt + 1))
    return None, err


def renew(key):
    """The key lasts 60 days and can be renewed once it is a day old. Renewed here every 20 days."""
    p = HOME / "key-dates.json"
    d = json.loads(p.read_text()) if p.exists() else {}
    if "since" not in d:
        write(p, json.dumps({"since": now().isoformat()}))
        return key
    if (now() - when(d["since"])).days < 20:
        return key
    j, err = call("https://graph.instagram.com/refresh_access_token?" + urllib.parse.urlencode({"grant_type": "ig_refresh_token", "access_token": key}), key)
    if j and j.get("access_token"):
        write(HOME / "token.txt", j["access_token"], private=True)
        write(p, json.dumps({"since": now().isoformat()}))
        print("key renewed")
        return j["access_token"]
    print("the key could not be renewed:", err)
    return key


def stats(media_id, reel, key):
    want = METRICS + (["reels_skip_rate"] if reel else [])
    err = None
    for metrics in (want, METRICS, ["reach", "saved", "shares", "likes", "comments"]):   # one unsupported name fails the whole call
        j, err = call(f"{media_id}/insights", key, metric=",".join(metrics))
        if j is not None:
            out = {}
            for d in j.get("data", []):
                v = d.get("values") or [{}]
                out[d["name"]] = v[0].get("value", (d.get("total_value") or {}).get("value"))
            return out, None
    return None, err


def cmd_pull(days=30, everything=False, quiet=False):
    key = renew(read_key())
    c = db()
    have = {r[0] for r in c.execute("select distinct code from snap")}
    if not c.execute("select 1 from post where source='api'").fetchone():
        everything = True                       # the first pull reads the last two years
    j, err = call("me/media", key, fields="id,caption,media_type,media_product_type,timestamp,permalink,shortcode,is_shared_to_feed", limit=50)
    if j is None:
        sys.exit("Instagram said no: " + err)
    listed = read = failed = 0
    done = False
    while j and not done:
        for m in j.get("data", []):
            t = dt.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z").astimezone(dt.timezone.utc)
            age = (now() - t).total_seconds() / 86400
            if age > 730 or (not everything and age > days):
                done = True
                break
            if m.get("media_product_type") == "STORY":
                continue
            code = (m.get("shortcode") or code_of(m.get("permalink")))[:11]
            reel = m.get("media_product_type") == "REELS"
            kind = "REEL" if reel else "CAROUSEL" if m.get("media_type") == "CAROUSEL_ALBUM" else m.get("media_type") or "IMAGE"
            shared = m.get("is_shared_to_feed")
            c.execute("insert into post values (?,?,?,?,?,?,?) on conflict(code) do update set id=excluded.id, type=excluded.type, "
                      "posted=excluded.posted, caption=excluded.caption, shared=excluded.shared, source='api'",
                      (code, m["id"], kind, t.isoformat(timespec="seconds"), m.get("caption"), None if shared is None else int(shared), "api"))
            listed += 1
            if age > days and code in have and not everything:
                continue
            s, err = stats(m["id"], reel, key)
            if s is None:
                failed += 1
                continue
            c.execute("insert or replace into snap values (?,?,?,?,?,?,?,?,?,?)",
                      [code, now().isoformat(timespec="minutes"), age] + [s.get(k) for k in METRICS] + [s.get("reels_skip_rate")])
            read += 1
            if read % 50 == 0:
                c.commit()
                print(f"... {read} posts read", flush=True)
            time.sleep(0.2)
        nxt = (j.get("paging") or {}).get("next")
        j, err = call(nxt, key) if nxt and not done else (None, None)
        if err:
            print("stopped early:", err)
    c.commit()
    if not quiet:
        print(f"{listed} posts listed, numbers read for {read}" + (f", {failed} refused ({err})" if failed else ""))


# ---------- the bank: every post, its copies, its strength ----------
class Bank:
    """Reels only. A reel's strength is its reach divided by the middle feed reel of the same month."""

    def __init__(self, today=None):
        self.c = db()
        self.now = now()
        self.today = today or dt.date.today()
        self.set = settings()
        tags = {r["code"]: r for r in self.c.execute("select * from tag")}
        fol = {r["code"]: r for r in self.c.execute("select * from follows")}
        last = {r["code"]: r for r in self.c.execute("select * from snap s where pulled=(select max(pulled) from snap where code=s.code)")}
        self.p = {}
        for r in self.c.execute("select * from post where type='REEL' order by posted"):
            t, s, f = tags.get(r["code"]), last.get(r["code"]), fol.get(r["code"])
            self.p[r["code"]] = dict(
                code=r["code"], posted=when(r["posted"]), day=when(r["posted"]).astimezone().date(), caption=" ".join((r["caption"] or "").split()),
                place=(t and t["place"]) or ("trial" if r["shared"] == 0 else "feed"), kind=(t and t["kind"]) or "no kind yet", copy_of=t and t["copy_of"],
                no=t and t["no"], reach=s["reach"] if s and s["age"] >= SETTLED else None, follows=f["n"] if f else None, freach=(f["reach"] if f else None) or (s["reach"] if s else None))
        self.family = self._families()
        self._usual = {}
        self.booked = [(r["code"], dt.date.fromisoformat(r["day"]), r["place"], None) for r in self.c.execute("select * from booked")]
        q = HOME / "queue.json"                  # post.py's line: a repost waiting there counts as booked
        for r in json.loads(q.read_text(encoding="utf-8")) if q.exists() else []:
            if r["copy_of"] and r["status"] in ("waiting for your yes", "approved"):
                self.booked.append((r["copy_of"], dt.date.fromisoformat(r["at"][:10]), "trial" if r["trial"] else "feed", r["id"]))

    def _families(self):
        parent = {}

        def root(x):
            while parent.get(x, x) != x:
                x = parent[x]
            return x
        for k, v in self.p.items():
            if v["copy_of"] and v["copy_of"] != "none" and v["copy_of"] in self.p and root(k) != root(v["copy_of"]):
                parent[root(k)] = root(v["copy_of"])
        groups = {}
        for k in self.p:
            groups.setdefault(root(k), []).append(k)
        return {k: g for g in groups.values() for k in g}

    def usual(self, day):
        """The middle reach of the feed reels of that month. With under 5 that month, the 45 days on each side."""
        k = (day.year, day.month)
        if k not in self._usual:
            feed = [v for v in self.p.values() if v["place"] == "feed" and v["reach"]]
            L = [v["reach"] for v in feed if (v["day"].year, v["day"].month) == k]
            if len(L) < 5:
                mid = dt.date(day.year, day.month, 15)
                L = [v["reach"] for v in feed if abs((v["day"] - mid).days) <= 60]
            self._usual[k] = statistics.median(L) if len(L) >= 5 else None
        return self._usual[k]

    def strength(self, code):
        v = self.p[code]
        u = self.usual(v["day"])
        return v["reach"] / u if v["reach"] and u else None

    def runs(self, code):
        """(day, strength) of each feed run of this video, oldest first."""
        L = [(self.p[k]["posted"], self.strength(k)) for k in self.family[code] if self.p[k]["place"] == "feed"]
        return sorted((a, x) for a, x in L if x is not None)

    def best(self, code):
        return max((x for _, x in self.runs(code)), default=None)

    def last_out(self, code):
        return max(self.p[k]["day"] for k in self.family[code])

    def total_follows(self, code):
        return sum(self.p[k]["follows"] or 0 for k in self.family[code])

    def timing(self, code, day, place, own=None):
        gap = {"feed": FEED_GAP, "trial": TRIAL_GAP}
        free = self.last_out(code) + dt.timedelta(gap[place])
        if day < free:
            return f"last out {self.last_out(code)}, open again {free}"
        for k, b, w, i in self.booked:
            if (own is None or i != own) and k in self.family[code] and ((b <= day and (day - b).days < gap[place]) or (b > day and (b - day).days < gap[w])):
                return f"already booked for {b} ({w})"
        return None

    def verdict(self, code, day, own=None):
        """None when the video has earned a feed slot on that day, else the reason it has not."""
        fam = [self.p[k] for k in self.family[code]]
        no = next((v["no"] for v in fam if v["no"]), None)
        if no:
            return "on your no list: " + no
        if self.set["oldest"] and min(v["day"] for v in fam).isoformat() < self.set["oldest"]:
            return f"first posted before {self.set['oldest']}"
        runs, bar = self.runs(code), self.set["bar"]
        if not runs:
            return "no settled feed run on file, so nothing shows it earned a slot"
        best = max(x for _, x in runs)
        if best < bar:
            return f"best run {best:.2f}x its month, the bar is {bar}x"
        if len(runs) >= 2 and runs[-1][1] < 1:
            return f"it faded: best run {best:.2f}x, last run {runs[-1][1]:.2f}x"
        return self.timing(code, day, "feed", own)

    def trial_verdict(self, code, day, own=None):
        """None when the video may go out as a trial on that day, else the reason it may not."""
        fam = [self.p[k] for k in self.family[code]]
        no = next((v["no"] for v in fam if v["no"]), None)
        if no:
            return "on your no list: " + no
        if self.set["oldest"] and min(v["day"] for v in fam).isoformat() < self.set["oldest"]:
            return f"first posted before {self.set['oldest']}"
        return self.timing(code, day, "trial", own)

    def heads(self):
        """One code per video: its strongest feed run, or its newest copy."""
        seen, out = set(), []
        for k in self.p:
            if k in seen:
                continue
            fam = self.family[k]
            seen.update(fam)
            out.append(max(fam, key=lambda q: (self.p[q]["place"] == "feed", self.strength(q) or 0, self.p[q]["posted"])))
        return out

    def line(self, code):
        v, b = self.p[code], self.best(code)
        f = self.total_follows(code)
        return f"{code}  {f'{b:.2f}x' if b else 'no read'}  {v['kind']}, {f:.0f} follows on file, last out {self.last_out(code)}  | {v['caption'][:60] or 'no caption'}"


def rate(L):
    """Follows per 1,000 people reached, and the same without the best reel."""
    f, r = sum(a for a, _ in L), sum(b for _, b in L)
    rest = sorted(L, reverse=True)[1:]
    f2, r2 = sum(a for a, _ in rest), sum(b for _, b in rest)
    return 1000 * f / r if r else 0, 1000 * f2 / r2 if r2 else None


def rates(b, since):
    G = {}
    for v in b.p.values():
        if v["day"] >= since and v["follows"] is not None and (v["freach"] or 0) >= 200:
            G.setdefault((v["place"], v["kind"]), []).append((v["follows"], v["freach"]))
    out = [dict(place=p, kind=k, n=len(L), reach=sum(r for _, r in L), follows=sum(f for f, _ in L), rate=rate(L)[0], rest=rate(L)[1]) for (p, k), L in G.items()]
    return sorted(out, key=lambda o: (o["place"], -(o["rest"] or 0)))


BANDS = [("3x or more", 3, 1e9), ("2x to 3x", 2, 3), ("1.5x to 2x", 1.5, 2), ("1.25x to 1.5x", 1.25, 1.5), ("1x to 1.25x", 1, 1.25), ("under 1x", 0, 1)]


def bands(b):
    """Every feed repost: how strong its best earlier run was, against how the repost did."""
    X = []
    for k, v in b.p.items():
        if v["place"] != "feed" or b.strength(k) is None:
            continue
        before = [x for t, x in b.runs(k) if t < v["posted"]]
        if before:
            X.append((max(before), b.strength(k)))
    out = []
    for name, lo, hi in BANDS:
        L = [x for o, x in X if lo <= o < hi]
        out.append(dict(name=name, lo=lo, n=len(L), ok=sum(x >= 1 for x in L), flop=sum(x <= 0.5 for x in L), mid=statistics.median(L) if L else None))
    return out


# ---------- commands ----------
def cmd_start():
    c = db()
    if not (HOME / "settings.json").exists():
        save_settings(settings())
    q = lambda s: c.execute(s).fetchone()[0]
    posts, reels = q("select count(*) from post"), q("select count(*) from post where type='REEL'")
    print(f"Folder: {HOME}")
    print(f"Posts on file: {posts} ({reels} reels), with a follower number: {q('select count(*) from follows')}, with a kind: {q('select count(*) from tag where kind is not null')}")
    print("API key: " + ("there" if (HOME / "token.txt").exists() else "none (fine if you use `import`)"))
    print("Profile: " + ("there" if (HOME / "PROFILE.md").exists() else "missing: fill in PROFILE.md with your Claude first"))
    if not posts:
        print("Next: get your numbers in with `import FILE.csv` or `pull`.")
    elif q("select count(*) from tag where kind is not null") < reels / 2:
        print("Next: `label` and `kind`, then `copies`, then `audit`.")
    else:
        print("Next: `audit`.")


def cmd_label(n):
    c = db()
    L = c.execute("select p.code, p.posted, p.caption from post p left join tag t on t.code=p.code where p.type='REEL' and t.kind is null order by p.posted desc").fetchall()
    kinds = [r[0] for r in c.execute("select kind from tag where kind is not null group by kind order by count(*) desc")]
    print(f"{len(L)} reels have no kind yet." + (f" Kinds so far: {', '.join(kinds)}" if kinds else " Pick 4 to 8 kinds that fit this account and use the same words each time."))
    for r in L[:n]:
        print(f"{r['code']}  {r['posted'][:10]}  https://www.instagram.com/reel/{r['code']}/  {' '.join((r['caption'] or 'no caption').split())[:140]}")


def cmd_kind(kind, codes):
    c = db()
    if not codes:
        sys.exit('use: kind "recipes" CODE CODE ...')
    for k in codes:
        tag(c, known(c, k), kind=kind.strip().lower())
    c.commit()
    print(f"{len(codes)} set to {kind.strip().lower()}")


def shingles(t):
    w = re.findall(r"[a-z0-9']+", re.sub(r"#\w+", " ", (t or "").lower()))[:80]
    return {tuple(w[i:i + 3]) for i in range(len(w) - 2)}


def cmd_copies():
    b = Bank()
    S = [(k, shingles(v["caption"])) for k, v in b.p.items()]
    S = [(k, s) for k, s in S if len(s) >= 6]
    common = {}
    for _, s in S:
        for x in s:
            common[x] = common.get(x, 0) + 1
    stock = {x for x, n in common.items() if n > max(6, len(S) * 0.01)}      # a sign-off that stands under many posts is not a match
    S = [(k, s - stock) for k, s in S]
    out = []
    for i, (new, a) in enumerate(S):
        if b.p[new]["copy_of"] or len(a) < 6:
            continue
        hits = [(len(a & o) / max(len(a), len(o)), old) for old, o in S[:i] if len(o) >= 6]
        if hits and max(hits)[0] >= 0.6:
            out.append((max(hits)[0], new, max(hits)[1]))
    print(f"{len(out)} pairs have nearly the same caption. Look at both before you say yes: a series can share a caption and not be the same video.")
    for x, new, old in sorted(out, reverse=True):
        print(f"copy {new} {old}   # {x:.0%} alike, {b.p[new]['day']} and {b.p[old]['day']}: {b.p[new]['caption'][:60]}")
    print("Reposts that went out with a new caption do not show here. Ask which videos were posted more than once.")


def cmd_copy(new, old):
    c = db()
    new = known(c, new)
    old = "none" if old == "none" else known(c, old)
    if new == old:
        sys.exit("those are the same post")
    tag(c, new, copy_of=old)
    c.commit()
    print(f"{new} is " + ("not a repost" if old == "none" else f"a repost of {old}"))


def cmd_place(place, codes):
    c = db()
    for k in codes:
        tag(c, known(c, k), place=place)
    c.commit()
    print(f"{len(codes)} marked as {place}")


def cmd_no(code, why):
    c = db()
    tag(c, known(c, code), no=None if why == "off" else (why or "you said no"))
    c.commit()
    print("taken off the no list" if why == "off" else "it will not be offered again")


def cmd_oldest(day):
    s = settings()
    s["oldest"] = None if day == "off" else parse_day(day).isoformat()
    save_settings(s)
    print(f"nothing from before {s['oldest']} will be offered" if s["oldest"] else "no oldest day any more")


ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def page(code):
    """The reel's own insights page: only its owner, signed in, can open it."""
    n = 0
    for ch in code:
        n = n * 64 + ALPHABET.index(ch)
    return f"https://www.instagram.com/insights/media/{n}/"


def cmd_follows(rest, n):
    c = db()
    if len(rest) >= 2:
        code = known(c, rest[0])
        age = (now() - when(c.execute("select posted from post where code=?", (code,)).fetchone()[0])).total_seconds() / 86400
        c.execute("insert or replace into follows values (?,?,?,?,?)", (code, float(rest[1]), float(rest[2]) if len(rest) > 2 else None, age, now().isoformat(timespec="minutes")))
        c.commit()
        print(f"{code}: {float(rest[1]):.0f} follows")
        return
    b, lo = Bank(), dt.date.today() - dt.timedelta(FEED_GAP)
    ages = {r["code"]: r["age"] or 0 for r in c.execute("select code, age from follows")}
    todo = []
    for k, v in b.p.items():
        age = (b.now - v["posted"]).total_seconds() / 86400
        if v["day"] >= lo and (v["reach"] or 0) >= 200 and (k not in ages or (ages[k] < 6 and age >= 8)):
            todo.append((v["place"] != "feed", -v["reach"], k))
    print(f"{len(todo)} reels from the last 12 weeks need a follower number (read at 3 days old, again after 8). Then: follows CODE NUMBER")
    for _, r, k in sorted(todo)[:n]:
        print(f"{k}  {b.p[k]['place']}  reach {-r:,.0f}  {page(k)}  {b.p[k]['caption'][:50]}")


def cmd_audit(days=FEED_GAP, quiet=False):
    b = Bank()
    since = b.today - dt.timedelta(days)
    R = [v for v in b.p.values() if v["day"] >= since]
    L = [f"# Audit, {since} to {b.today}", "", "## What went out"]
    for place in ("feed", "trial"):
        X = [v for v in R if v["place"] == place]
        again = sum(any(b.p[q]["posted"] < v["posted"] for q in b.family[v["code"]]) for v in X)
        kinds = {}
        for v in X:
            kinds[v["kind"]] = kinds.get(v["kind"], 0) + 1
        L.append(f"- {place.capitalize()}: {len(X)} reels, {len(X) - again} new and {again} reposts. " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items(), key=lambda z: -z[1])))
    L += ["", "## What turns into followers (follows per 1,000 people reached)", "| Kind | Where | Reels read | Reach | Follows | Per 1,000 | Without its best reel |", "|---|---|---|---|---|---|---|"]
    T = rates(b, since)
    for o in T:
        rest = "one reel only" if o["rest"] is None else f"{o['rest']:.2f}"
        L.append(f"| {o['kind']} | {o['place']} | {o['n']}{' (few: a lead only)' if o['n'] < FEW else ''} | {o['reach']:,.0f} | {o['follows']:,.0f} | {o['rate']:.2f} | {rest} |")
    got = {p: (sum(v["follows"] is not None for v in R if v["place"] == p), sum(v["place"] == p for v in R)) for p in ("feed", "trial")}
    L += ["", f"Follower numbers on file: {got['feed'][0]} of {got['feed'][1]} feed reels, {got['trial'][0]} of {got['trial'][1]} trials. Missing ones: `follows`."]
    fams = {}
    for v in R:
        if v["follows"]:
            fams[b.family[v["code"]][0]] = max((q for q in b.family[v["code"]] if q in b.p), key=lambda q: b.p[q]["follows"] or 0)
    L += ["", "## The videos that brought the most followers", "| Reel | Kind | Follows | Best run | On the feed again from | As a trial again from |", "|---|---|---|---|---|---|"]
    for k in sorted(fams.values(), key=lambda q: -b.total_follows(q))[:15]:
        x = b.best(k)
        L.append(f"| {k} {b.p[k]['caption'][:40].replace('|', ' ')} | {b.p[k]['kind']} | {b.total_follows(k):,.0f} | {f'{x:.2f}x' if x else 'no read'} | {b.last_out(k) + dt.timedelta(FEED_GAP)} | {b.last_out(k) + dt.timedelta(TRIAL_GAP)} |")
    L += ["", "## Feed reposts: does a strong first run mean a strong second run?", "| Best earlier run | Reposts | Reached your usual | Half or less | Middle result |", "|---|---|---|---|---|"]
    B = bands(b)
    for o in B:
        L.append(f"| {o['name']} | {o['n']}{' (few)' if 0 < o['n'] < FEW else ''} | {o['ok']} | {o['flop']} | {f'''{o['mid']:.2f}x''' if o['mid'] is not None else '-'} |")
    if not sum(o["n"] for o in B):
        L.append("\nNo feed repost with a settled earlier run is on file yet. If you do repost, run `copies` so I know which ones they are.")
    L += ["", f"The bar for a feed repost is {b.set['bar']}x."]
    text = "\n".join(L)
    write(HOME / f"audit-{b.today}.md", text + "\n")
    if not quiet:
        print(text + f"\n\nsaved {HOME / f'audit-{b.today}.md'}")
    return T, B, got


def cmd_repost(n, day):
    b = Bank()
    heads = b.heads()
    ok = sorted((k for k in heads if not b.verdict(k, day)), key=lambda k: -b.best(k))
    print(f"{len(ok)} of {len(heads)} videos have earned a feed slot on {day} (bar {b.set['bar']}x, {FEED_GAP} days since they were last out)")
    for k in ok[:n]:
        print("  " + b.line(k))
    if ok:
        print("Look at the first 4 seconds of each one before it goes out.")
    else:
        print("An empty slot beats a weak repost: film something, or wait.")


def cmd_trials(n, day):
    b = Bank()
    out, first = [], 0
    for k in b.heads():
        x = b.best(k)
        if b.trial_verdict(k, day):
            continue
        if b.total_follows(k) < GOOD_FOLLOWS and (x or 0) < b.set["bar"]:
            continue
        if not b.verdict(k, day):
            first += 1                          # a trial now would lock it off the feed for 84 days
            continue
        out.append(k)
    out.sort(key=lambda k: (-b.total_follows(k), -(b.best(k) or 0)))
    print(f"{len(out)} videos can go out as a trial on {day}. Change something first, like a tighter zoom (references/posting.md).")
    for k in out[:n]:
        print("  " + b.line(k))
    if first:
        print(f"{first} more are strong and free, but the feed should get them first: `repost`.")


def cmd_check(code, day):
    b = Bank()
    code = known(b.c, code)
    if code not in b.p:
        sys.exit("that post is not a reel, and this only judges reels")
    runs = ", ".join(f"{t.astimezone().date()} {x:.2f}x" for t, x in b.runs(code)) or "none settled"
    print(b.line(code) + f"\n  feed runs: {runs}")
    why, t = b.verdict(code, day), b.trial_verdict(code, day)
    print(f"  feed on {day}: " + (f"NO, {why}" if why else "yes, it earned it"))
    print(f"  trial on {day}: " + (f"NO, {t}" if t else "yes" + (", but give it to the feed first" if not why else "")))


def clock(s):
    try:
        t = dt.datetime.strptime(s, "%H:%M")
    except ValueError:
        sys.exit(f"{s} is not a time. Use 24-hour times like 09:00 and 19:00.")
    return t.hour * 60 + t.minute


def cmd_day(n, start, end, day):
    a, z = clock(start), clock(end)
    if n < 1 or z < a:
        sys.exit("use: day 5 09:00 19:00")
    b = Bank()
    pool = sorted((k for k in b.heads() if not b.verdict(k, day)), key=lambda k: -b.best(k))
    step = (z - a) / (n - 1) if n > 1 else 0
    print(f"{day}: {n} posts" + (f", one every {step:.0f} minutes" if n > 1 else "") + ". New posts first. These reposts earned a slot if you have no new one:")
    prev = None
    for i in range(n):
        k = next((k for k in pool if b.p[k]["kind"] != prev), pool[0] if pool else None)      # not the same kind twice in a row when it can be helped
        m = round(a + i * step)
        if k:
            pool.remove(k)
            prev = b.p[k]["kind"]
        print(f"  {m // 60:02d}:{m % 60:02d}  " + (b.line(k) if k else "OPEN: a new post, or leave it empty"))


def cmd_book(code, day, place):
    c = db()
    code = known(c, code)
    if day == "off":
        c.execute("delete from booked where code=?", (code,))
        print("forgotten")
    else:
        d = parse_day(day)
        b = Bank()
        if code not in b.p:
            sys.exit("that post is not a reel, and this only judges reels")
        why = b.verdict(code, d) if place == "feed" else b.trial_verdict(code, d)
        if why:
            sys.exit(f"not booked for {d}: {why}")
        c.execute("insert or replace into booked values (?,?,?)", (code, d.isoformat(), place))
        print(f"{code} booked for {d} ({place}). This only remembers it: you still schedule it in Instagram.")
    c.commit()


def cmd_today(hours=30):
    c = db()
    old = [(r["code"], r["age"] * 24, r["views"]) for r in c.execute(
        "select s.code, s.age, s.views from snap s join post p on p.code=s.code left join tag t on t.code=p.code where s.age<2 and s.views>0 and p.type='REEL' "
        "and coalesce(t.place, case when p.shared=0 then 'trial' else 'feed' end)='feed' and p.posted>=?", ((now() - dt.timedelta(32)).isoformat(),))]
    cmd_pull(days=hours / 24, quiet=True)
    b, X = Bank(), []
    for k, v in b.p.items():
        age = (b.now - v["posted"]).total_seconds() / 3600
        if v["place"] != "feed" or age > hours:
            continue
        s = c.execute("select views, skip from snap where code=? order by pulled desc limit 1", (k,)).fetchone()
        if not s or s["views"] is None:
            continue
        near = {}
        for q, a, views in old:
            if q != k and abs(a - age) <= max(0.8, age * 0.2) and (q not in near or abs(a - age) < near[q][0]):
                near[q] = (abs(a - age), views)
        usual = statistics.median(x[1] for x in near.values()) if len(near) >= FEW else None
        x = s["views"] / usual if usual else None
        if x is not None and age >= 1 and v["day"] == b.today:
            X.append(x)
        skip = "" if s["skip"] is None else f", {s['skip']:.0f}% skipped in 3 seconds"
        print(f"{v['posted'].astimezone():%a %H:%M}  {k}  {age:.1f}h  {s['views']:,.0f} views{skip}  " + (f"{x:.2f}x your usual at this age (from {len(near)} posts)" if x is not None else "too few earlier reads at this age to compare"))
    if X:
        m = statistics.median(X)
        print(f"TODAY: {len(X)} posts an hour old or more, the middle one is {m:.2f}x your usual." + (" Look at what is still to go out today." if len(X) >= 4 and m < 0.7 else ""))
    else:
        print("Nothing to judge yet. Each run is kept, so this gets firmer when you use it at a few times of day.")


def move_bar(s, B, today):
    """One step at most a week, and only with 12 or more reposts of proof."""
    if s["bar"] not in LADDER:
        s["bar"] = min(LADDER, key=lambda x: abs(x - s["bar"]))
    i, by = LADDER.index(s["bar"]), {o["lo"]: o for o in B}
    if s["bar_moved"] and (today - dt.date.fromisoformat(s["bar_moved"])).days < 7:
        return f"bar stays at {s['bar']}x"
    up, down = by.get(s["bar"]), by.get(LADDER[i - 1]) if i else None
    if up and up["n"] >= 12 and up["ok"] / up["n"] < 0.4 and i < len(LADDER) - 1:
        s.update(bar=LADDER[i + 1], bar_moved=str(today))
        return f"bar UP to {s['bar']}x: only {up['ok']} of {up['n']} reposts at {up['name']} reached your usual"
    if down and down["n"] >= 12 and down["ok"] / down["n"] >= 0.5:
        s.update(bar=LADDER[i - 1], bar_moved=str(today))
        return f"bar DOWN to {s['bar']}x: {down['ok']} of {down['n']} reposts at {down['name']} reached your usual"
    return f"bar stays at {s['bar']}x"


def cmd_learn():
    T, B, got = cmd_audit(quiet=True)
    s = settings()
    note = move_bar(s, B, dt.date.today())
    save_settings(s)
    b = Bank()
    lo = b.today - dt.timedelta(10)
    new, again = [], []
    for k, v in b.p.items():
        x = b.strength(k)
        if v["place"] == "feed" and v["day"] >= lo and x is not None:
            (again if any(t < v["posted"] for t, _ in b.runs(k)) else new).append(x)
    mid = lambda L: f"{statistics.median(L):.2f}x (n {len(L)})" if L else "none read"
    top = next((o for o in T if o["place"] == "feed" and o["n"] >= FEW and o["rest"] is not None), None)
    line = (f"{b.today} | feed, last 10 days with 3 days to settle: reposts {mid(again)}, new {mid(new)} | {note} | best kind for followers: "
            + (f"{top['kind']} {top['rest']:.2f} per 1,000 without its best reel (n {top['n']})" if top else "not enough read yet")
            + f" | follower numbers {got['feed'][0]}/{got['feed'][1]} feed, {got['trial'][0]}/{got['trial'][1]} trials")
    p = HOME / "LOG.md"
    keep = [x for x in (p.read_text(encoding="utf-8").splitlines() if p.exists() else []) if not x.startswith(str(b.today) + " | feed,")]
    write(p, "\n".join(keep + [line]) + "\n")
    print(line)


def parse_day(s):
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        sys.exit(f"{s} is not a date. Use YYYY-MM-DD.")


def main(argv):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    a, opt = [], {}
    i = 0
    while i < len(argv):
        if argv[i] in ("--n", "--days", "--date"):
            if i + 1 >= len(argv):
                sys.exit(f"{argv[i]} needs a value")
            opt[argv[i][2:]] = argv[i + 1]
            i += 2
        elif argv[i] == "--all":
            opt["all"] = True
            i += 1
        else:
            a.append(argv[i])
            i += 1
    cmd, rest = (a[0], a[1:]) if a else ("help", [])
    need = {"kind": 2, "copy": 2, "trial": 1, "feed": 1, "no": 1, "oldest": 1, "check": 1, "day": 1, "book": 2}
    if len(rest) < need.get(cmd, 0):
        sys.exit(f"`{cmd}` needs more. " + next(x.strip() for x in __doc__.splitlines() if x.strip().startswith(cmd + " ")))
    try:
        n, days = int(opt.get("n", 0)), int(opt.get("days", 0))
        count = int(rest[0]) if cmd == "day" else 0
    except ValueError:
        sys.exit("that needs a whole number")
    day = parse_day(opt["date"]) if "date" in opt else dt.date.today()
    if cmd == "start": cmd_start()
    elif cmd == "import": cmd_import(rest)
    elif cmd == "pull": cmd_pull(days or 30, "all" in opt)
    elif cmd == "label": cmd_label(n or 40)
    elif cmd == "kind": cmd_kind(rest[0], rest[1:])
    elif cmd == "copies": cmd_copies()
    elif cmd == "copy": cmd_copy(rest[0], rest[1])
    elif cmd in ("trial", "feed"): cmd_place(cmd, rest)
    elif cmd == "follows": cmd_follows(rest, n or 30)
    elif cmd == "no": cmd_no(rest[0], " ".join(rest[1:]))
    elif cmd == "oldest": cmd_oldest(rest[0])
    elif cmd == "audit": cmd_audit(days or FEED_GAP)
    elif cmd == "repost": cmd_repost(n or 20, day)
    elif cmd == "trials": cmd_trials(n or 20, day)
    elif cmd == "check": cmd_check(rest[0], day)
    elif cmd == "day": cmd_day(count, *(rest[1:3] if len(rest) >= 3 else ("09:00", "19:00")), day)
    elif cmd == "book": cmd_book(rest[0], rest[1], "trial" if "trial" in rest[2:] else "feed")
    elif cmd == "today": cmd_today()
    elif cmd == "learn": cmd_learn()
    else:
        print(__doc__)
        sys.exit(0 if cmd in ("help", "-h", "--help") else 2)


if __name__ == "__main__":
    main(sys.argv[1:])
