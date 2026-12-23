#!/usr/bin/env python3
"""post.py: puts videos and carousels you said yes to on Instagram at the time you chose, through the official Instagram API.

Nothing goes out without `approve`. The yes is tied to that exact file, caption and time: change one and it needs a new yes.
Needs: the API key in token.txt with the publishing permission, ffmpeg, and cloudflared (references/setup.md, parts 3 and 4).

  check FILE                                   does the file fit Instagram's rules? Nothing is sent
  add FILE --at "2027-01-05 09:00" --caption-file F [--trial] [--copy-of CODE] [--cover-ms N]
                                               put it in line, waiting for your yes. FILE can be a folder with 01.jpg, 02.jpg ... (a carousel)
                                               A video that was ever up before needs --copy-of and the code of that post
  queue                                        what is in line, what waits for your yes, what went out
  approve ID [ID ...] --said "your words"      your yes. Only you can give it
  move ID "2027-01-05 12:30" | remove ID       change the time (needs a new yes), or take it out of the line
  run [--dry]                                  post what is due now (the schedule calls this every 10 minutes)
  quota                                        posts used in the last 24 hours, and the limit
  schedule show | on | off                     Mac: pull the numbers every day at 6:00 and run the poster every 10 minutes
"""
import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import plistlib
import queue as queues
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ig

HOME = ig.HOME
QUEUE, OUTBOX = HOME / "queue.json", HOME / "outbox"
GAP = 20               # minutes between two feed posts, whatever the queue says
HAND = 30              # minutes to wait after you posted to the feed by hand
LATE = 180             # a post this many minutes late waits for a new time instead of going out at night
OPEN = ("waiting for your yes", "approved")
LABELS = {"daily": "com.iggrowth.daily", "poster": "com.iggrowth.poster"}


class Refused(Exception):
    """Instagram answered and said no."""


class Stopped(Exception):
    """You took it out or moved it while it was being sent."""


class NoAnswer(Exception):
    """No answer came back, so the call may or may not have worked."""


# ---------- the line ----------
def load():
    return json.loads(QUEUE.read_text(encoding="utf-8")) if QUEUE.exists() else []


def save(q):
    HOME.mkdir(parents=True, exist_ok=True)
    ig.write(QUEUE, json.dumps(q, indent=1, ensure_ascii=False))


@contextlib.contextmanager
def editing():
    """The line, locked while it is changed, so the poster and you never overwrite each other. Saved only when nothing went wrong."""
    HOME.mkdir(parents=True, exist_ok=True)
    lock, t0 = HOME / "queue.lock", time.time()
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
            break
        except FileExistsError:
            if time.time() - t0 > 60:                 # left behind by a crash
                lock.unlink(missing_ok=True)
            time.sleep(0.05)
    try:
        q = load()
        yield q
        save(q)
    finally:
        lock.unlink(missing_ok=True)


def put(row, if_same=False, **changes):
    """Change only these fields of one row, in the line as it is on disk now and in the copy at hand. None takes a field out.
    if_same: leave the line alone when you took the post out or moved it meanwhile."""
    with editing() as q:
        r = find(q, row["id"])
        same = r["status"] == "approved" and r["at"] == row["at"]
        for r in ([r] if same or not if_same else []) + [row]:
            r.update(changes)
            for k in [k for k in changes if changes[k] is None]:
                r.pop(k)


def find(q, i):
    r = next((r for r in q if r["id"] == i), None)
    return r or sys.exit(f"nothing in line is called {i}. See `queue`.")


def at(s):
    try:
        return dt.datetime.strptime(s, "%Y-%m-%d %H:%M")
    except ValueError:
        sys.exit(f'{s} is not a time. Use "YYYY-MM-DD HH:MM", 24-hour.')


def slides(folder):
    return sorted(p for p in Path(folder).iterdir() if re.fullmatch(r"\d\d\.jpe?g", p.name.lower()))


def content(path):
    h = hashlib.sha256()
    for f in slides(path) if Path(path).is_dir() else [Path(path)]:
        with open(f, "rb") as fh:
            for part in iter(lambda: fh.read(1 << 20), b""):
                h.update(part)
    return h.hexdigest()


def fingerprint(path, caption, cover):
    return hashlib.sha256(f"{content(path)}\0{caption}\0{cover}".encode()).hexdigest()


def problems(path):
    """Meta's rules for a reel, and 2 to 10 pictures for a carousel."""
    p = Path(path)
    if p.is_dir():
        n = len(slides(p))
        return [] if 2 <= n <= 10 else [f"a carousel needs 2 to 10 pictures named 01.jpg, 02.jpg ...; this folder has {n}"]
    if not p.is_file():
        return [f"no such file: {p}"]
    if p.suffix.lower() not in (".mp4", ".mov"):
        return ["the video must be an .mp4 or .mov file"]
    if not shutil.which("ffprobe"):
        return ["ffmpeg is not installed, so the file cannot be checked (Mac: brew install ffmpeg)"]
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate:format=duration,size", "-of", "json", str(p)],
                       capture_output=True, text=True)
    if r.returncode:
        return ["the file cannot be read as a video"]
    j = json.loads(r.stdout)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    secs, size, out = float(j["format"]["duration"]), int(j["format"]["size"]), []
    if not v:
        return ["there is no picture in this file"]
    if v["codec_name"] not in ("h264", "hevc"):
        out.append(f"video is {v['codec_name']}, it must be H.264 or HEVC")
    if a and a["codec_name"] != "aac":
        out.append(f"sound is {a['codec_name']}, it must be AAC")
    n, d = (int(x) for x in v["r_frame_rate"].split("/"))
    if not 23 <= (n / d if d else 0) <= 60:
        out.append(f"{n / d if d else 0:.0f} frames a second, it must be 23 to 60")
    if v["width"] > 1920:
        out.append(f"{v['width']} wide, 1920 is the most")
    if not 3 <= secs <= 900:
        out.append(f"{secs:.0f} seconds long, it must be 3 seconds to 15 minutes")
    if size > 300e6:
        out.append(f"{size / 1e6:.0f} MB, 300 is the most")
    return out


def earned(row, day):
    """A repost is held to the same rules as in ig.py, once when it joins the line and again right before it goes out."""
    if not row.get("copy_of"):
        return None
    b = ig.Bank()
    if row["copy_of"] not in b.p:
        return f"{row['copy_of']} is not on file"
    if row["trial"]:
        return b.trial_verdict(row["copy_of"], day, row["id"])
    return b.verdict(row["copy_of"], day, row["id"])


def cmd_check(path):
    bad = problems(path)
    print("\n".join("PROBLEM: " + x for x in bad) or "fits Instagram's rules")
    sys.exit(1 if bad else 0)


def cmd_add(a):
    src = Path(a.file).expanduser()
    bad = problems(src)
    if bad:
        sys.exit("not added:\n" + "\n".join(bad))
    if a.trial and src.is_dir():
        sys.exit("only a reel can be a trial")
    t = at(a.at)
    if t < dt.datetime.now():
        sys.exit(f"{a.at} is in the past")
    caption = Path(a.caption_file).expanduser().read_text(encoding="utf-8").strip()
    same = content(src)
    with editing() as q:
        for old in q:
            if old["video"] == same and old["status"] != "removed" and not a.copy_of:
                sys.exit(f"not added: this same file is {old['id']} ({old['status']}{', ' + old['link'] if old.get('link') else ''}). If you mean to repost it, add --copy-of and the code of that post")
        n = 1 + max((int(r["id"][1:]) for r in q), default=0)
        row = dict(id=f"P{n}", at=a.at, trial=a.trial, copy_of=ig.code_of(a.copy_of) if a.copy_of else None, cover_ms=a.cover_ms, caption=caption,
                   source=str(src), status=OPEN[0], video=same)
        why = earned(row, t.date())
        if why:
            sys.exit("not added, this repost has not earned it: " + why)
        OUTBOX.mkdir(parents=True, exist_ok=True)
        dst = OUTBOX / (row["id"] if src.is_dir() else row["id"] + src.suffix.lower())      # a copy: what you say yes to cannot change under you
        if src.is_dir():
            shutil.rmtree(dst, ignore_errors=True)
            dst.mkdir()
            for f in slides(src):
                shutil.copy2(f, dst / f.name)
        else:
            shutil.copy2(src, dst)
        row.update(file=str(dst), mark=fingerprint(dst, caption, a.cover_ms))
        q.append(row)
    print(f"{row['id']} is in line for {a.at} ({'trial' if a.trial else 'feed'}), waiting for your yes. Watch it first: {dst}")
    if not a.copy_of and not src.is_dir():
        print("If this video was ever up before, in any version, remove it and add it again with --copy-of and the code of that post.")


def cmd_queue():
    q = load()
    for r in sorted((r for r in q if r["status"] in OPEN), key=lambda r: r["at"]):
        print(f"{r['id']}  {r['at']}  {'trial' if r['trial'] else 'feed '}  {r['status']}{'  repost of ' + r['copy_of'] if r['copy_of'] else ''}  | {r['caption'][:60]!r}  {Path(r['source']).name}")
    rest = [r for r in q if r["status"] not in OPEN and r["status"] != "removed"]
    for r in rest[-10:]:
        print(f"{r['id']}  {r['at']}  {r['status']}  {r.get('link') or r.get('why') or ''}")
    if not q:
        print("the line is empty")


def cmd_approve(ids, said):
    if not said.strip():
        sys.exit('your own words are needed: --said "yes, post it"')
    with editing() as q:
        for i in ids:
            r = find(q, i)
            if r["status"] not in OPEN:
                sys.exit(f"{i} is {r['status']}" + (". Move it to a new time first." if r["status"] in ("missed", "failed") else ""))
            if at(r["at"]) < dt.datetime.now():
                sys.exit(f"{i} was set for {r['at']}, which is past. Move it first.")
            if fingerprint(r["file"], r["caption"], r["cover_ms"]) != r["mark"]:
                sys.exit(f"{i}: the file changed after it was added. Remove it and add it again.")
        for i in ids:
            find(q, i).update(status="approved", said=said, approved=dt.datetime.now().isoformat(timespec="seconds"))
    print(f"{', '.join(ids)} approved. It goes out at its time while this computer is awake and online.")


def changeable(q, i):
    r = find(q, i)
    if r["status"] not in OPEN + ("missed", "failed"):
        sys.exit(f"{i} is {r['status']}")
    return r


def cmd_move(i, when):
    t = at(when)
    if t < dt.datetime.now():
        sys.exit(f"{when} is in the past")
    with editing() as q:
        r = changeable(q, i)
        if r.get("sent"):
            sys.exit(f"{i} was already handed to Instagram and may be public. Look at your profile first. If it is not there, remove it and add it again")
        why = earned(r, t.date())
        if why:
            sys.exit("not moved: " + why)
        r.update(at=when, status=OPEN[0])
        for k in ("said", "approved", "cid", "tries", "why"):          # a new time needs a new yes, and an upload only lasts a day
            r.pop(k, None)
    print(f"{i} is now set for {when}, waiting for your yes")


def cmd_remove(i):
    with editing() as q:
        r = changeable(q, i)
        r["status"] = "removed"
    print(f"{i} is out of the line" + (". It was already handed to Instagram, so look at your profile: it may be public" if r.get("sent") else ""))


# ---------- Instagram ----------
def call(method, path, key, **params):
    params["access_token"] = key
    url, body = f"{ig.API}/{path}", None
    if method == "GET":
        url += "?" + urllib.parse.urlencode(params)
    else:
        body = urllib.parse.urlencode(params).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, method=method), timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            m = json.load(e).get("error", {}).get("message", "")
        except ValueError:
            m = ""
        text = f"{e.code} {m}".replace(key, "[key]")          # the key never reaches the screen or the log
        raise (NoAnswer if e.code >= 500 else Refused)(text) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise NoAnswer(type(e).__name__) from None


def serve(files):
    """Instagram fetches the file from a web address. So this computer shows only these files, under names nobody can guess, for the few minutes it takes."""
    d = Path(tempfile.mkdtemp(prefix="iggrowth-"))
    names = []
    for f in files:
        n = secrets.token_urlsafe(24) + f.suffix.lower()
        try:
            os.link(f, d / n)
        except OSError:
            shutil.copy2(f, d / n)
        names.append(n)
    (d / "index.html").write_text("")           # so the folder never lists the names
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    procs = [subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(d)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]

    def close():
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
        shutil.rmtree(d, ignore_errors=True)

    ways = []
    if shutil.which("cloudflared"):
        ways.append(("Cloudflare", [shutil.which("cloudflared"), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"], r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com"))
    if shutil.which("ssh"):        # the second way, for the days Cloudflare's free links do not answer
        ways.append(("Pinggy", ["ssh", "-F", os.devnull, "-T", "-p", "443", "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={HOME / 'link_known_hosts'}", "-o", "PubkeyAuthentication=no",
                                "-o", "IdentityAgent=none", "-o", "NumberOfPasswordPrompts=0", "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=15", f"-R0:127.0.0.1:{port}", "guest@free.pinggy.io"],
                     r"https://[a-z0-9.-]+\.(?:pinggy-free\.link|pinggy\.link|pinggy\.net)"))
    try:
        for label, cmd, pattern in ways * 2:
            tun = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
            procs.append(tun)
            lines, base, t0 = queues.Queue(), None, time.time()
            threading.Thread(target=lambda o=tun.stdout, l=lines: [l.put(x) for x in o], daemon=True).start()
            while time.time() - t0 < 30 and not base:
                try:
                    m = re.search(pattern, lines.get(timeout=1))
                    base = m and m.group(0)
                except queues.Empty:
                    if tun.poll() is not None:
                        break
            if base:
                time.sleep(8)               # asking before the address exists makes the miss stick
                for _ in range(12):
                    try:
                        r = urllib.request.Request(f"{base}/{names[0]}", method="HEAD", headers={"User-Agent": "curl/8.7.1"})
                        with urllib.request.urlopen(r, timeout=10) as x:
                            if x.status == 200 and int(x.headers.get("Content-Length") or 0) == files[0].stat().st_size:
                                return [f"{base}/{n}" for n in names], close
                    except (urllib.error.URLError, OSError, ValueError):
                        pass
                    time.sleep(2)
            print(f"the {label} link did not answer, trying the next one", flush=True)
            tun.terminate()
    except BaseException:
        close()
        raise
    close()
    raise NoAnswer("no link to this computer worked, so nothing was sent" + ("" if ways else " (install cloudflared)"))


def ready(cid, key, minutes=25):
    t0 = time.time()
    while time.time() - t0 < minutes * 60:
        try:
            s = call("GET", cid, key, fields="status_code,status")
        except NoAnswer:
            s = {}
        c = s.get("status_code")
        if c in ("FINISHED", "PUBLISHED"):
            return c
        if c in ("ERROR", "EXPIRED"):
            raise Refused(f"Instagram could not use the file: {s.get('status') or c}")
        time.sleep(10)
    raise NoAnswer("Instagram was still working on the file after 25 minutes")


def upload(row, key, uid):
    """Send the file. It is not public yet: that is the next step."""
    f = Path(row["file"])
    files = slides(f) if f.is_dir() else [f]
    urls, close = serve(files)
    try:
        if f.is_dir():
            kids = []
            for u in urls:
                k = call("POST", f"{uid}/media", key, image_url=u, is_carousel_item="true")["id"]
                ready(k, key)
                kids.append(k)
            cid = call("POST", f"{uid}/media", key, media_type="CAROUSEL", children=",".join(kids), caption=row["caption"])["id"]
        else:
            p = dict(media_type="REELS", video_url=urls[0], caption=row["caption"], thumb_offset=str(row["cover_ms"]))
            p.update({"trial_params": json.dumps({"graduation_strategy": "MANUAL"})} if row["trial"] else {"share_to_feed": "true"})
            cid = call("POST", f"{uid}/media", key, **p)["id"]
        ready(cid, key)
        return cid
    finally:
        close()


def went_out(row, key, uid):
    """A post whose answer got lost: is it public? Instagram's own record decides, so the same thing never goes out twice."""
    if call("GET", row["cid"], key, fields="status_code").get("status_code") != "PUBLISHED":
        return None
    since = dt.datetime.fromisoformat(row["sent"]).astimezone() - dt.timedelta(minutes=5)
    for m in call("GET", f"{uid}/media", key, fields="id,caption,timestamp", limit="10")["data"]:
        if dt.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z") >= since and (m.get("caption") or "").strip() == row["caption"]:
            return m["id"]
    return "unknown"


def claim(row):
    """The last look before it goes public: is the yes still there, for this same time? From here on it cannot be moved."""
    with editing() as q:
        r = find(q, row["id"])
        if r["status"] != "approved" or r["at"] != row["at"] or r["mark"] != row["mark"]:
            raise Stopped
        if r.get("sent") and r["sent"] != row.get("sent"):      # two runs at the same moment: the first one has it
            raise Stopped
        r["sent"] = row["sent"] = r.get("sent") or dt.datetime.now().isoformat(timespec="seconds")


def publish(row, key, uid):
    if not row.get("cid"):
        put(row, if_same=True, cid=upload(row, key, uid))
    mid = went_out(row, key, uid) if row.get("sent") else None
    if not mid:
        if row.get("sent") and dt.datetime.now() - at(row["at"]) > dt.timedelta(minutes=LATE):
            put(row, sent=None)
            raise Refused("Instagram never showed it as public and its time passed. Look at your profile, then give it a new time with `move`")
        claim(row)
        try:
            mid = call("POST", f"{uid}/media_publish", key, creation_id=row["cid"])["id"]
        except Refused:
            mid = went_out(row, key, uid)            # one upload can only go public once, so a no can mean it already did
            if not mid:
                put(row, sent=None)
                raise
        except NoAnswer:
            time.sleep(20)
            mid = went_out(row, key, uid)
    if not mid:
        raise NoAnswer("Instagram does not show it as public yet")      # it stays marked as sent, and the next run asks again
    put(row, status="posted", mid=mid, posted=dt.datetime.now().isoformat(timespec="seconds"))      # on file before anything else can go wrong
    try:
        m = call("GET", mid, key, fields="permalink") if mid != "unknown" else {}
    except (Refused, NoAnswer):
        m = {}
    put(row, link=m.get("permalink") or "public, open your profile to see it")
    if m.get("permalink") and not Path(row["file"]).is_dir():
        c, code = ig.db(), ig.code_of(m["permalink"])
        c.execute("insert or ignore into post values (?,?,?,?,?,?,?)", (code, mid, "REEL", ig.now().isoformat(timespec="seconds"), row["caption"], 0 if row["trial"] else 1, "api"))
        ig.tag(c, code, place="trial" if row["trial"] else "feed", copy_of=row["copy_of"] or "none")
        if row["copy_of"]:
            k = c.execute("select kind from tag where code=?", (row["copy_of"],)).fetchone()
            ig.tag(c, code, kind=k and k["kind"])
        c.commit()


def tell(text):
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M} {text}", flush=True)
    if sys.platform == "darwin" and not os.environ.get("IG_GROWTH_QUIET"):
        subprocess.run(["osascript", "-e", "on run a", "-e", 'display notification (item 1 of a) with title "Instagram poster"', "-e", "end run", text], capture_output=True)


def alive(pid):
    if os.name == "nt":
        return str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def cmd_run(dry):
    """At most one post a run. A post up to 3 hours late still goes out; later than that it waits for a new time."""
    lock = HOME / "poster.pid"
    if lock.exists() and lock.read_text().strip().isdigit() and alive(int(lock.read_text())):
        return
    now = dt.datetime.now()
    q = load()
    late = [r for r in q if r["status"] in OPEN and now - at(r["at"]) > dt.timedelta(minutes=LATE) and not r.get("sent")]
    if late and not dry:
        for r in late:
            put(r, status="missed", why="its time passed. Give it a new one with `move`")
        tell(f"{len(late)} posts missed their time: {', '.join(r['id'] for r in late)}")
    due = sorted((r for r in q if r["status"] == "approved" and at(r["at"]) <= now), key=lambda r: r["at"])
    last = max((dt.datetime.fromisoformat(r["posted"]) for r in q if r.get("posted") and not r["trial"]), default=None)
    if last and now - last < dt.timedelta(minutes=GAP):
        due = [r for r in due if r["trial"]]                                # a trial never has to wait for the feed
    if dry:
        print("due now: " + (", ".join(r["id"] for r in due) or "nothing"))
        return
    if not due:
        return
    row = due[0]
    lock.write_text(str(os.getpid()))
    awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())]) if shutil.which("caffeinate") else None
    try:
        if not row.get("sent"):
            if fingerprint(row["file"], row["caption"], row["cover_ms"]) != row["mark"]:
                raise Refused("the file or caption changed after your yes")
            why = earned(row, now.date())
            if why:
                raise Refused("held, " + why)
        key = ig.renew(ig.read_key())
        uid = call("GET", "me", key, fields="user_id")["user_id"]
        if not row["trial"] and not row.get("sent"):
            mine = {r.get("mid") for r in q}
            for m in call("GET", f"{uid}/media", key, fields="id,timestamp,is_shared_to_feed", limit="5")["data"]:
                age = (ig.now() - dt.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")).total_seconds() / 60
                if m.get("is_shared_to_feed") is not False and m["id"] not in mine and age < HAND:
                    print(f"{now:%H:%M} you posted by hand {age:.0f} minutes ago, {row['id']} waits")
                    return
        publish(row, key, uid)
        tell(f"{row['id']} is up: {row['link']}")
    except Stopped:
        tell(f"{row['id']} did not go out: you took it out or moved it, or another run is sending it")
    except Refused as e:
        put(row, if_same=True, status="failed", why=str(e))
        tell(f"{row['id']} did not go out: {e}")
    except NoAnswer as e:
        put(row, if_same=True, tries=row.get("tries", 0) + 1)
        if row["tries"] >= 4 and not row.get("sent"):
            put(row, if_same=True, status="failed", why=f"tried 4 times: {e}")
        tell(f"{row['id']} not up yet ({e})" + ("" if row["status"] == "failed" else ", it is tried again in 10 minutes"))
    finally:
        lock.unlink(missing_ok=True)
        if awake:
            awake.terminate()
            awake.wait()


def cmd_quota():
    key = ig.read_key()
    try:
        d = call("GET", call("GET", "me", key, fields="user_id")["user_id"] + "/content_publishing_limit", key, fields="config,quota_usage")["data"][0]
    except (Refused, NoAnswer) as e:
        sys.exit(f"Instagram did not answer that: {e}")
    print(f"posted through the API in the last 24 hours: {d['quota_usage']} of {d['config']['quota_total']}")


# ---------- the schedule ----------
def jobs():
    here, py = Path(__file__).resolve().parent, sys.executable
    env = {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin", "IG_GROWTH_HOME": str(HOME)}
    log = str(HOME / "schedule.log")
    base = lambda label, args, **when: dict(Label=label, ProgramArguments=args, EnvironmentVariables=env, StandardOutPath=log, StandardErrorPath=log, **when)
    both = f'"$0" "{here}/ig.py" pull && "$0" "{here}/ig.py" learn'
    return {"daily": base(LABELS["daily"], ["/bin/sh", "-c", both, py], StartCalendarInterval={"Hour": 6, "Minute": 0}),
            "poster": base(LABELS["poster"], [py, str(here / "post.py"), "run"], StartInterval=600)}


def cmd_schedule(what):
    here = Path(__file__).resolve().parent
    if sys.platform != "darwin":
        print("This part sets itself up on a Mac only. On Windows (Task Scheduler) or Linux (cron), ask your Claude to run these two on a schedule. Not tested there:")
        print(f'  every day at 6:00:    "{sys.executable}" "{here / "ig.py"}" pull   and then   "{sys.executable}" "{here / "ig.py"}" learn')
        print(f'  every 10 minutes:     "{sys.executable}" "{here / "post.py"}" run')
        return
    folder = Path.home() / "Library" / "LaunchAgents"
    for name, job in jobs().items():
        p = folder / (job["Label"] + ".plist")
        if what == "show":
            print(f"# {p} ({'on' if p.exists() else 'off'})\n" + plistlib.dumps(job).decode())
            continue
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{job['Label']}"], capture_output=True)
        if what == "off":
            p.unlink(missing_ok=True)
            print(f"{name}: off")
            continue
        folder.mkdir(parents=True, exist_ok=True)
        HOME.mkdir(parents=True, exist_ok=True)
        p.write_bytes(plistlib.dumps(job))
        r = subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(p)], capture_output=True, text=True)
        print(f"{name}: " + ("on" if r.returncode == 0 else "NOT on, " + r.stderr.strip()))
    if what == "on":
        print(f"What happens is written to {HOME / 'schedule.log'}. The computer has to be awake and online.")


def main():
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")
    sub.add_parser("check").add_argument("file")
    p = sub.add_parser("add")
    p.add_argument("file")
    p.add_argument("--at", required=True)
    p.add_argument("--caption-file", required=True)
    p.add_argument("--trial", action="store_true")
    p.add_argument("--copy-of")
    p.add_argument("--cover-ms", type=int, default=0)
    sub.add_parser("queue")
    p = sub.add_parser("approve")
    p.add_argument("ids", nargs="+")
    p.add_argument("--said", required=True)
    p = sub.add_parser("move")
    p.add_argument("id")
    p.add_argument("at")
    sub.add_parser("remove").add_argument("id")
    sub.add_parser("run").add_argument("--dry", action="store_true")
    sub.add_parser("quota")
    sub.add_parser("schedule").add_argument("what", choices=["show", "on", "off"])
    a = ap.parse_args()
    if a.cmd == "check": cmd_check(a.file)
    elif a.cmd == "add": cmd_add(a)
    elif a.cmd == "queue": cmd_queue()
    elif a.cmd == "approve": cmd_approve(a.ids, a.said)
    elif a.cmd == "move": cmd_move(a.id, a.at)
    elif a.cmd == "remove": cmd_remove(a.id)
    elif a.cmd == "run": cmd_run(a.dry)
    elif a.cmd == "quota": cmd_quota()
    elif a.cmd == "schedule": cmd_schedule(a.what)


if __name__ == "__main__":
    main()
