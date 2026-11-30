#!/usr/bin/env python3
"""PyIDM v3 - Internet Download Manager (single file, Python 3.8+; video downloads use yt-dlp + ffmpeg, bundled in the Windows exe).
Segmented multi-connection downloads, pause/resume (survives restart), queue, speed limit, retries,
ftp://, HLS .m3u8, video sites via yt-dlp, scheduler, web UI (Arabic), Chrome extension, app window.
Local API is protected: per-install token, Host/Origin checks, no wildcard CORS, paths confined to the download dir.
  python3 idm.py serve [--port 8765] [--dir ~/Downloads]   # UI at http://127.0.0.1:8765
  python3 idm.py app                                         # UI in a Chrome/Edge app window
  python3 idm.py extension DIR [--port 8765]                 # writes the Chrome extension (with token config)
  python3 idm.py tools                                       # shows which yt-dlp / ffmpeg are used
  python3 idm.py get URL [-n 8] [-o DIR]                     # command line
"""
import os, sys, re, json, time, secrets, hmac, threading, argparse, uuid, shutil
import urllib.request, urllib.parse, urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

UA = "PyIDM/3.0"
CHUNK = 64 * 1024
EXT_ID = "eglnpmlgmgjaojgmhfeddeonlnbplhie"  # fixed id of the generated extension (public key embedded in its manifest)
EXT_KEY = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAletols8PVq98da3AhHx/VCeratKPuxfqK0lrFf02LmCZ+dlGu+azklW1N+SP5HAyXeQe78lWL5FYBPlAWgCb7bRLPoi6gdwoKh2E17KIiIJHJfJ4SMKzg84kkn0CqwixI1m2vB1n5jO3RxWDk4XrpwdMFF4XhSjAvq1qkrauYB/VWEzW1oorM0fJMLN+2vnXGYFtO6qTX8bXxjtEZj/e/u7rDAWiU7aAk7dWppcstQvGlGxbSNSoeIyPPf5wuPyzpXYwUMaJI8nW5px7e1tTVSfnrQKkYkU3HFpSFz/yXhfZ0De3zsaVQGudj2ZOeZJqxrlefUkWTt1Z8z9KuHh1YQIDAQAB"

def safe_name(n):
    n = urllib.parse.unquote(n).strip().replace("\\", "/").split("/")[-1]
    n = re.sub(r'[<>:"|?*\x00-\x1f]', "_", n).strip(" .")
    return n or "download"

def within(base, path):
    """True only if path resolves inside base (blocks ../ and symlink escapes)."""
    b = os.path.realpath(base); p = os.path.realpath(path)
    return p == b or p.startswith(b + os.sep)

def home_dir():
    return os.environ.get("PYIDM_HOME") or os.path.join(os.path.expanduser("~"), ".pyidm")

def load_token():
    """Per-install random API token, created on first run in ~/.pyidm/token (owner-only)."""
    h = home_dir(); os.makedirs(h, exist_ok=True); p = os.path.join(h, "token")
    try:
        t = open(p).read().strip()
        if len(t) >= 32: return t
    except OSError: pass
    t = secrets.token_urlsafe(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f: f.write(t)
    return t

def unique_path(d, name):
    name = safe_name(name); p = os.path.join(d, name); base, ext = os.path.splitext(name); i = 1
    while os.path.exists(p) or os.path.exists(p + ".idm"):
        p = os.path.join(d, "%s (%d)%s" % (base, i, ext)); i += 1
    return p

def probe(url):
    """Return (size or None, accepts_ranges, filename)."""
    size, ranges = None, False
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Range": "bytes=0-0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            hdrs = r.headers; code = r.status; cr = hdrs.get("Content-Range")
            if code == 206 and cr and "/" in cr and cr.split("/")[-1].isdigit():
                size = int(cr.split("/")[-1]); ranges = True
            else:
                cl = hdrs.get("Content-Length"); size = int(cl) if cl and cl.isdigit() else None
            final = r.geturl()
    except urllib.error.HTTPError as e:
        if e.code != 416: raise
        hdrs = e.headers; final = url
    cd = hdrs.get("Content-Disposition") or ""
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)"?', cd, re.I)
    name = safe_name(m.group(1)) if m else safe_name(urllib.parse.urlparse(final).path)
    return size, ranges, name

class Download:
    def __init__(self, url, dest_dir, conns=8, limit=0, did=None):
        self.id = did or uuid.uuid4().hex[:8]
        self.url, self.dir, self.conns, self.limit = url, dest_dir, conns, limit
        self.name = None; self.path = None; self.size = None; self.ranges = False
        self.status = "queued"; self.error = ""; self.done = 0; self.speed = 0.0
        self.segs = []; self.start_at = 0
        self.lock = threading.Lock(); self.stop = threading.Event(); self.threads = []
        self.added = time.time()

    def meta_path(self): return (self.path + ".idm") if self.path else None
    def save(self):
        if not self.path: return
        with self.lock:
            d = dict(id=self.id, url=self.url, dir=self.dir, conns=self.conns, limit=self.limit, name=self.name,
                     path=self.path, size=self.size, ranges=self.ranges, segs=self.segs)
        tmp = self.meta_path() + ".tmp"
        with open(tmp, "w") as f: json.dump(d, f)
        os.replace(tmp, self.meta_path())
    @classmethod
    def load(cls, mp):
        d = json.load(open(mp))
        if not within(os.path.dirname(mp), d["path"]) or not within(os.path.dirname(mp), d["dir"]):
            raise ValueError("state outside download dir")
        x = make_download(d["url"], d["dir"], d["conns"], d.get("limit", 0)); x.id = d["id"]
        x.name, x.path, x.size, x.ranges, x.segs = d["name"], d["path"], d["size"], d["ranges"], d["segs"]
        x.done = sum(s[2] for s in x.segs); x.status = "paused"
        return x

    def view(self):
        return dict(id=self.id, url=self.url, name=self.name or self.url, size=self.size, done=self.done,
                    status=self.status, speed=int(self.speed), error=self.error, path=self.path,
                    start_at=self.start_at, note=getattr(self, "note", ""),
                    eta=(int((self.size - self.done) / self.speed) if self.size and self.speed > 1 else None))

    def part(self, i): return "%s.part%d" % (self.path, i)

    def prepare(self):
        if self.path: return
        self.size, self.ranges, self.name = probe(self.url)
        os.makedirs(self.dir, exist_ok=True)
        self.path = unique_path(self.dir, self.name); self.name = os.path.basename(self.path)
        if not within(self.dir, self.path): raise RuntimeError("refusing to write outside the download folder")
        n = self.conns if (self.ranges and self.size and self.size > 256 * 1024) else 1
        if self.size and n > 1:
            step = self.size // n; self.segs = []
            for i in range(n):
                s = i * step; e = self.size - 1 if i == n - 1 else (i + 1) * step - 1
                self.segs.append([s, e, 0])
        else:
            self.segs = [[0, (self.size - 1) if self.size else -1, 0]]
        self.save()

    def run(self):
        self.status = "downloading"; self.error = ""; self.stop.clear()
        try:
            self.prepare()
            self.threads = []
            for i, seg in enumerate(self.segs):
                if seg[1] >= 0 and seg[2] >= seg[1] - seg[0] + 1: continue
                t = threading.Thread(target=self.seg_worker, args=(i,), daemon=True); t.start(); self.threads.append(t)
            last_t, last_b = time.time(), self.done; lastsave = time.time()
            while any(t.is_alive() for t in self.threads):
                time.sleep(0.25); now = time.time()
                if now - last_t >= 0.5:
                    self.speed = (self.done - last_b) / (now - last_t); last_t, last_b = now, self.done
                if now - lastsave > 2: self.save(); lastsave = now
            self.speed = 0; self.save()
            if self.error: self.status = "error"; return
            if self.stop.is_set(): self.status = self.status if self.status == "canceled" else "paused"; return
            self.finish()
        except Exception as e:
            self.error = str(e); self.status = "error"; self.speed = 0

    def seg_worker(self, i):
        seg = self.segs[i]; tries = 0
        while not self.stop.is_set():
            start = seg[0] + seg[2]
            if seg[1] >= 0 and start > seg[1]: return
            try:
                h = {"User-Agent": UA}
                if self.ranges and seg[1] >= 0: h["Range"] = "bytes=%d-%d" % (start, seg[1])
                elif seg[2] > 0:
                    seg[2] = 0; self.recount(); open(self.part(i), "wb").close()
                with urllib.request.urlopen(urllib.request.Request(self.url, headers=h), timeout=30) as r:
                    if self.ranges and seg[1] >= 0 and r.status != 206: raise IOError("server ignored Range")
                    mode = "ab" if seg[2] > 0 else "wb"
                    with open(self.part(i), mode) as f:
                        if mode == "ab": f.truncate(seg[2])
                        f.seek(0, 2)
                        while not self.stop.is_set():
                            want = CHUNK
                            if seg[1] >= 0: want = min(CHUNK, seg[1] - seg[0] + 1 - seg[2])
                            if want <= 0: return
                            b = r.read(want)
                            if not b:
                                if seg[1] < 0: seg[1] = seg[0] + seg[2] - 1; return
                                raise IOError("connection closed early")
                            f.write(b)
                            with self.lock: seg[2] += len(b); self.done += len(b)
                            self.throttle(len(b))
                tries = 0
            except Exception as e:
                tries += 1; self.recount()
                if tries > 5: self.error = "segment %d: %s" % (i, e); self.stop.set(); return
                time.sleep(min(2 * tries, 8))

    def recount(self): self.done = sum(s[2] for s in self.segs)

    def throttle(self, n):
        if self.limit > 0:
            time.sleep(n / float(self.limit) / max(1, len([t for t in self.threads if t.is_alive()])))

    def finish(self):
        with open(self.path, "wb") as out:
            for i in range(len(self.segs)):
                with open(self.part(i), "rb") as p: shutil.copyfileobj(p, out, 1 << 20)
        if self.size and os.path.getsize(self.path) != self.size:
            self.error = "size mismatch after merge"; self.status = "error"; return
        for i in range(len(self.segs)):
            try: os.remove(self.part(i))
            except OSError: pass
        try: os.remove(self.meta_path())
        except OSError: pass
        self.size = self.size or os.path.getsize(self.path); self.done = self.size; self.status = "completed"

    def cleanup(self):
        if self.path:
            for i in range(len(self.segs)):
                try: os.remove(self.part(i))
                except OSError: pass
            try: os.remove(self.meta_path())
            except OSError: pass

class FTPDownload(Download):
    """ftp://user:pass@host/path - single stream, resumes with REST."""
    def _conn(self):
        import ftplib
        u = urllib.parse.urlparse(self.url)
        f = ftplib.FTP(); f.connect(u.hostname, u.port or 21, timeout=30)
        f.login(urllib.parse.unquote(u.username or "anonymous"), urllib.parse.unquote(u.password or "pyidm@example.com"))
        f.voidcmd("TYPE I"); return f, urllib.parse.unquote(u.path)
    def prepare(self):
        if self.path: return
        f, p = self._conn()
        try: self.size = f.size(p)
        except Exception: self.size = None
        f.quit(); self.ranges = True
        self.name = safe_name(p); os.makedirs(self.dir, exist_ok=True)
        self.path = unique_path(self.dir, self.name); self.name = os.path.basename(self.path)
        if not within(self.dir, self.path): raise RuntimeError("refusing to write outside the download folder")
        self.segs = [[0, (self.size - 1) if self.size else -1, 0]]; self.save()
    def seg_worker(self, i):
        seg = self.segs[i]; tries = 0
        class Stop(Exception): pass
        while not self.stop.is_set():
            try:
                f, p = self._conn()
                with open(self.part(i), "ab") as out:
                    out.truncate(seg[2]); out.seek(0, 2)
                    def cb(b):
                        if self.stop.is_set(): raise Stop()
                        out.write(b)
                        with self.lock: seg[2] += len(b); self.done += len(b)
                        self.throttle(len(b))
                    try: f.retrbinary("RETR " + p, cb, rest=seg[2] or None)
                    except Stop:
                        try: f.close()
                        except Exception: pass
                        return
                if seg[1] < 0: seg[1] = seg[2] - 1
                f.quit(); return
            except Exception as e:
                tries += 1; self.recount()
                if tries > 5: self.error = "ftp: %s" % e; self.stop.set(); return
                time.sleep(min(2 * tries, 8))

class StreamDownload(Download):
    """Base for downloads without .part segments (HLS, yt-dlp)."""
    def meta_path(self): return None
    def save(self): pass
    def run(self):
        self.status = "downloading"; self.error = ""; self.stop.clear()
        try:
            self.work()
            if self.error: self.status = "error"
            elif self.stop.is_set(): self.status = "canceled" if self.status == "canceled" else "paused"
            else: self.status = "completed"
        except Exception as e:
            self.error = str(e); self.status = "error"
        self.speed = 0
    def cleanup(self): pass

def _get(url, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout) as r: return r.read()

class HLSDownload(StreamDownload):
    """.m3u8 playlists (not encrypted): picks best variant, downloads segments in parallel, joins into .ts"""
    def work(self):
        url = self.url; txt = _get(url).decode("utf-8", "replace")
        if "#EXT-X-STREAM-INF" in txt:
            best, bw, lines = None, -1, txt.splitlines()
            for k, l in enumerate(lines):
                m = re.search(r"BANDWIDTH=(\d+)", l)
                if l.startswith("#EXT-X-STREAM-INF") and m and int(m.group(1)) > bw:
                    nxt = next((x for x in lines[k + 1:] if x and not x.startswith("#")), None)
                    if nxt: best, bw = urllib.parse.urljoin(url, nxt), int(m.group(1))
            if best: url = best; txt = _get(url).decode("utf-8", "replace")
        if "#EXT-X-KEY" in txt and "METHOD=NONE" not in txt: raise RuntimeError("encrypted HLS is not supported")
        segs = [urllib.parse.urljoin(url, l.strip()) for l in txt.splitlines() if l.strip() and not l.startswith("#")]
        if not segs: raise RuntimeError("no segments in playlist")
        base = re.sub(r"\.m3u8$", "", safe_name(urllib.parse.urlparse(self.url).path), flags=re.I) or "video"
        os.makedirs(self.dir, exist_ok=True)
        if not self.path:
            self.path = unique_path(self.dir, base + ".ts"); self.name = os.path.basename(self.path)
            if not within(self.dir, self.path): raise RuntimeError("refusing to write outside the download folder")
        tmp = self.path + ".segs"; os.makedirs(tmp, exist_ok=True)
        self.size = None; self.total = len(segs); idx = [0]; il = threading.Lock(); t0 = time.time()
        def w():
            while not self.stop.is_set() and not self.error:
                with il:
                    i = idx[0]; idx[0] += 1
                if i >= len(segs): return
                fp = os.path.join(tmp, "%06d" % i)
                if os.path.exists(fp): continue
                for a in range(4):
                    try: b = _get(segs[i]); break
                    except Exception as e:
                        if a == 3: self.error = "segment %d: %s" % (i, e); return
                        time.sleep(1 + a)
                open(fp + ".tmp", "wb").write(b); os.replace(fp + ".tmp", fp)
                with self.lock: self.done += len(b); self.nseg = getattr(self, "nseg", 0) + 1
                self.speed = self.done / max(0.1, time.time() - t0)
        ths = [threading.Thread(target=w, daemon=True) for _ in range(min(self.conns, 8))]
        [t.start() for t in ths]; [t.join() for t in ths]
        if self.error or self.stop.is_set(): return
        with open(self.path, "wb") as out:
            for i in range(len(segs)):
                with open(os.path.join(tmp, "%06d" % i), "rb") as p: shutil.copyfileobj(p, out, 1 << 20)
        shutil.rmtree(tmp, ignore_errors=True); self.size = os.path.getsize(self.path); self.done = self.size
    def view(self):
        v = Download.view(self)
        if not self.size and getattr(self, "total", 0): v["note"] = "%d/%d segments" % (getattr(self, "nseg", 0), self.total)
        return v

def tool_dirs():
    """Folders searched for bundled helper programs (ffmpeg): the PyInstaller bundle, the exe/script folder, their bin/."""
    out = []
    if getattr(sys, "frozen", False):
        if getattr(sys, "_MEIPASS", None): out += [os.path.join(sys._MEIPASS, "bin"), sys._MEIPASS]
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return out + [os.path.join(base, "bin"), base]

def find_tool(name):
    """Bundled copy first (so the exe works with nothing installed), then PATH."""
    for d in tool_dirs():
        for n in (name + ".exe", name):
            p = os.path.join(d, n)
            if os.path.isfile(p): return p
    return shutil.which(name)

def ffmpeg_dir():
    p = find_tool("ffmpeg")
    return os.path.dirname(p) if p else None

class _Stop(Exception): pass

class VideoDownload(StreamDownload):
    """Video sites (YouTube, Vimeo, ...) through yt-dlp. Uses the yt_dlp Python package (bundled in the exe,
    or pip install yt-dlp), else a yt-dlp program on PATH. ffmpeg (for merging) is bundled in the exe or taken from PATH."""
    def work(self):
        try: import yt_dlp
        except ImportError: yt_dlp = None
        if yt_dlp: return self.work_api(yt_dlp)
        exe = shutil.which("yt-dlp") or shutil.which("yt-dlp.exe")
        if not exe: raise RuntimeError("yt-dlp not installed: run  pip install yt-dlp")
        return self.work_proc(exe)

    def work_api(self, yt_dlp):
        self.name = "(video) " + self.url
        def hook(d):
            if self.stop.is_set(): raise _Stop()
            if d.get("status") == "downloading":
                self.done = int(d.get("downloaded_bytes") or 0)
                self.size = int(d.get("total_bytes") or d.get("total_bytes_estimate") or 0) or None
                self.speed = d.get("speed") or 0
        opts = {"outtmpl": os.path.join(self.dir, "%(title).150B [%(id)s].%(ext)s"), "noplaylist": True,
                "quiet": True, "no_warnings": True, "noprogress": True, "progress_hooks": [hook], "logger": None}
        fd = ffmpeg_dir()
        if fd: opts["ffmpeg_location"] = fd
        try:
            with yt_dlp.YoutubeDL(opts) as y:
                info = y.extract_info(self.url, download=True)
        except _Stop: return
        except Exception as e:
            if self.stop.is_set(): return
            self.error = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")[:300]; return
        if self.stop.is_set(): return
        rd = (info.get("requested_downloads") or [{}])[0]
        p = rd.get("filepath") or info.get("filepath")
        if p and within(self.dir, p) and os.path.exists(p):
            self.path = p; self.name = os.path.basename(p); self.size = os.path.getsize(p); self.done = self.size

    def work_proc(self, exe):
        import subprocess
        cmd = [exe, "--newline", "--no-playlist", "-o", os.path.join(self.dir, "%(title).150B [%(id)s].%(ext)s"),
               "--print", "after_move:filepath", "--progress", "--progress-template",
               "PROG %(progress.downloaded_bytes)s %(progress.total_bytes)s %(progress.total_bytes_estimate)s %(progress.speed)s"]
        fd = ffmpeg_dir()
        if fd: cmd += ["--ffmpeg-location", fd]
        cmd += ["--", self.url]
        self.name = "(video) " + self.url
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        errs = []
        for l in self.proc.stdout:
            l = l.strip()
            if l.startswith("PROG "):
                p = l.split()[1:]
                num = lambda x: float(x) if x not in ("NA", "None") else None
                try:
                    self.done = int(num(p[0]) or 0); self.size = int(num(p[1]) or num(p[2]) or 0) or None; self.speed = num(p[3]) or 0
                except Exception: pass
            elif l.startswith("ERROR"): errs.append(l)
            elif l and not l.startswith("["):
                if within(self.dir, l): self.path = l; self.name = os.path.basename(l)
            if self.stop.is_set(): self.proc.terminate(); break
        self.proc.wait()
        if self.proc.returncode and not self.stop.is_set(): self.error = (errs[-1] if errs else "yt-dlp failed")[:300]
        elif self.path and os.path.exists(self.path): self.size = os.path.getsize(self.path); self.done = self.size

VIDEO_SITES = re.compile(r"^https?://([\w-]+\.)*(youtube\.com|youtu\.be|vimeo\.com|facebook\.com|fb\.watch|twitter\.com|x\.com|instagram\.com|tiktok\.com|dailymotion\.com|twitch\.tv|soundcloud\.com)/", re.I)

def make_download(url, dest, conns, limit, mode=None):
    if url.lower().startswith("ftp://"): return FTPDownload(url, dest, conns, limit)
    if mode == "video" or VIDEO_SITES.match(url): return VideoDownload(url, dest, conns, limit)
    if re.search(r"\.m3u8($|\?)", url, re.I): return HLSDownload(url, dest, conns, limit)
    return Download(url, dest, conns, limit)

class Manager:
    def __init__(self, dest, max_active=3, conns=8, token=None):
        self.dest, self.max_active, self.conns = dest, max_active, conns
        self.token = token or load_token()
        self.items = {}; self.lock = threading.RLock(); self.limit = 0
        self.state = os.path.join(dest, ".idm_state"); os.makedirs(dest, exist_ok=True)
        self.load_state()
        threading.Thread(target=self.scheduler, daemon=True).start()

    def load_state(self):
        try:
            for l in open(self.state):
                l = l.strip()
                if l and os.path.exists(l) and within(self.dest, l):
                    try: d = Download.load(l); self.items[d.id] = d
                    except Exception: pass
        except OSError: pass
    def save_state(self):
        with open(self.state, "w") as f:
            for d in self.items.values():
                if d.status not in ("completed", "canceled") and d.meta_path(): f.write(d.meta_path() + "\n")

    def add(self, url, conns=None, start=True, mode=None, start_at=None):
        url = url.strip()
        if not re.match(r"^(https?|ftp)://", url, re.I): raise ValueError("only http/https/ftp URLs are supported")
        d = make_download(url, self.dest, conns or self.conns, self.limit, mode)
        d.start_at = float(start_at) if start_at else 0
        d.status = "queued" if start else "paused"
        with self.lock: self.items[d.id] = d
        return d
    def get(self, i):
        if i not in self.items: raise KeyError(i)
        return self.items[i]
    def pause(self, i):
        d = self.get(i)
        if d.status in ("downloading", "queued"):
            d.stop.set(); d.status = "paused" if d.status == "queued" else d.status
    def resume(self, i):
        d = self.get(i)
        if d.status in ("paused", "error") and not any(t.is_alive() for t in d.threads):
            d.status = "queued"; d.error = ""
    def remove(self, i, delete_files=False):
        d = self.get(i); was = d.status; d.status = "canceled"; d.stop.set()
        time.sleep(0.3)
        if delete_files or was != "completed": d.cleanup()
        if delete_files and d.path and os.path.exists(d.path) and within(self.dest, d.path): os.remove(d.path)
        with self.lock: self.items.pop(i, None)
        self.save_state()
    def set_limit(self, bps):
        self.limit = int(bps)
        for d in self.items.values(): d.limit = self.limit
    def scheduler(self):
        while True:
            with self.lock:
                active = [d for d in self.items.values() if d.status == "downloading"]
                for d in self.items.values():
                    if d.status == "queued" and len(active) < self.max_active and time.time() >= d.start_at:
                        threading.Thread(target=d.run, daemon=True).start(); d.status = "downloading"; active.append(d)
            time.sleep(0.3)
            try: self.save_state()
            except OSError: pass
    def list(self): return [d.view() for d in sorted(self.items.values(), key=lambda x: x.added)]

PAGE = r"""<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PyIDM</title><style>
:root{--bg:#0f172a;--card:#1e293b;--tx:#e2e8f0;--mu:#94a3b8;--ac:#38bdf8;--ok:#22c55e;--er:#ef4444}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 Tahoma,"Segoe UI",system-ui,sans-serif;background:var(--bg);color:var(--tx)}
header{padding:14px 18px;background:var(--card);display:flex;gap:10px;align-items:center;flex-wrap:wrap;position:sticky;top:0}
h1{font-size:18px;margin:0 0 0 12px}input,select,button{font:inherit;padding:8px 10px;border-radius:8px;border:1px solid #334155;background:#0b1220;color:var(--tx)}
#url{flex:1;min-width:200px}button{cursor:pointer;background:var(--ac);color:#04121f;border:0;font-weight:700}button.s{background:#334155;color:var(--tx)}
main{padding:14px;max-width:960px;margin:auto}.it{background:var(--card);border-radius:12px;padding:12px;margin-bottom:10px}
.n{font-weight:700;word-break:break-all}.m{color:var(--mu);font-size:13px;margin:4px 0;direction:ltr;text-align:right}.bar{height:10px;background:#0b1220;border-radius:6px;overflow:hidden}
.bar>i{display:block;height:100%;background:var(--ac)}.completed .bar>i{background:var(--ok)}.error .bar>i{background:var(--er)}
.row{display:flex;gap:6px;margin-top:8px;flex-wrap:wrap}.row button{padding:5px 10px;font-size:13px}.e{color:var(--er);font-size:13px}
</style><header><h1>PyIDM &#11015;</h1><input id=url placeholder="الصق رابط التحميل - Paste URL" dir=ltr>
<select id=n title="connections"><option>1<option>4<option selected>8<option>16</select>
<label style="color:var(--mu);font-size:13px"><input type=checkbox id=vid> فيديو</label><input id=at type=datetime-local title="جدولة / Schedule"><button onclick=add()>إضافة / Add</button>
<input id=lim type=number min=0 placeholder="KB/s limit" style="width:130px"><button class=s onclick=lim()>حد السرعة</button></header>
<main id=l></main><script>
const TK='__TOKEN__',H={'X-PyIDM-Token':TK};
const f=b=>b==null?'?':b<1024?b+' B':b<1048576?(b/1024).toFixed(1)+' KB':b<1073741824?(b/1048576).toFixed(1)+' MB':(b/1073741824).toFixed(2)+' GB';
const T={queued:'بالانتظار',downloading:'يحمّل',paused:'متوقف',completed:'مكتمل',error:'خطأ'};
async function api(p,b){const r=await fetch('/api/'+p,{method:'POST',headers:H,body:JSON.stringify(b||{})});return r.json()}
async function add(){const u=url.value.trim();if(!u)return;const r=await api('add',{url:u,conns:+n.value,mode:vid.checked?'video':null,start_at:at.value?new Date(at.value).getTime()/1000:null});if(r.error)alert(r.error);url.value='';at.value='';ld()}
function lim(){api('limit',{kbps:+document.getElementById('lim').value})}
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
async function ld(){const a=await (await fetch('/api/list',{headers:H})).json();l.innerHTML=a.map(d=>{const p=d.size?Math.floor(d.done*100/d.size):0;
return `<div class="it ${d.status}"><div class=n dir=ltr>${esc(d.name)}</div><div class=m>${T[d.status]||d.status} · ${p}% · ${f(d.done)} / ${f(d.size)}${d.speed?' · '+f(d.speed)+'/s':''}${d.eta!=null?' · ETA '+d.eta+'s':''}${d.note?' · '+esc(d.note):''}${d.status=='queued'&&d.start_at>Date.now()/1000?' · مجدول '+new Date(d.start_at*1000).toLocaleString():''}</div>
<div class=bar><i style="width:${p}%"></i></div>${d.error?'<div class=e>'+esc(d.error)+'</div>':''}
<div class=row>${d.status=='downloading'||d.status=='queued'?`<button class=s onclick="act('pause','${d.id}')">إيقاف مؤقت</button>`:''}${d.status=='paused'||d.status=='error'?`<button onclick="act('resume','${d.id}')">استئناف</button>`:''}<button class=s onclick="act('remove','${d.id}')">حذف</button></div></div>`}).join('')||'<p style=color:var(--mu)>لا يوجد تحميلات</p>'}
async function act(a,i){await api(a,{id:i});ld()}setInterval(ld,1000);ld()
</script></html>"""

def make_handler(mgr):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def allowed_origins(self):
            p = self.server.server_port
            return {"http://127.0.0.1:%d" % p, "http://localhost:%d" % p, "chrome-extension://" + EXT_ID}
        def host_ok(self):
            h = (self.headers.get("Host") or "").strip().lower()
            if h.startswith("[") and "]" in h: name, port = h[1:h.index("]")], h[h.index("]") + 2:]
            elif ":" in h: name, port = h.rsplit(":", 1)
            else: name, port = h, ""
            return name in ("127.0.0.1", "localhost", "::1") and port in ("", str(self.server.server_port))
        def origin_ok(self):
            o = self.headers.get("Origin"); return o is None or o in self.allowed_origins()
        def token_ok(self):
            return hmac.compare_digest((self.headers.get("X-PyIDM-Token") or "").encode(), mgr.token.encode())
        def send(self, code, body, ctype="application/json"):
            b = body if isinstance(body, bytes) else body.encode()
            self.send_response(code); self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff"); self.send_header("Referrer-Policy", "no-referrer")
            o = self.headers.get("Origin")
            if o and o in self.allowed_origins():
                self.send_header("Access-Control-Allow-Origin", o); self.send_header("Vary", "Origin")
            self.end_headers(); self.wfile.write(b)
        def guard(self, need_token=True):
            if not self.host_ok(): self.send(403, json.dumps({"error": "bad host"})); return False
            if not self.origin_ok(): self.send(403, json.dumps({"error": "origin not allowed"})); return False
            if need_token and not self.token_ok(): self.send(401, json.dumps({"error": "missing or wrong token"})); return False
            return True
        def do_OPTIONS(self):
            if not (self.host_ok() and self.origin_ok() and self.headers.get("Origin")):
                return self.send(403, json.dumps({"error": "not allowed"}))
            o = self.headers.get("Origin"); self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", o); self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "X-PyIDM-Token, Content-Type")
            self.send_header("Content-Length", "0"); self.end_headers()
        def do_GET(self):
            if self.path == "/":
                if not self.guard(need_token=False): return
                self.send(200, PAGE.replace("__TOKEN__", mgr.token), "text/html")
            elif self.path == "/api/list":
                if not self.guard(): return
                self.send(200, json.dumps(mgr.list()))
            else: self.send(404, "{}")
        def do_POST(self):
            if not self.guard(): return
            try:
                ln = int(self.headers.get("Content-Length") or 0)
                if ln > 65536: return self.send(413, json.dumps({"error": "too large"}))
                b = json.loads(self.rfile.read(ln) or b"{}"); p = self.path
                if p == "/api/add": d = mgr.add(b.get("url", ""), b.get("conns"), mode=b.get("mode"), start_at=b.get("start_at")); r = d.view()
                elif p == "/api/pause": mgr.pause(b["id"]); r = {}
                elif p == "/api/resume": mgr.resume(b["id"]); r = {}
                elif p == "/api/remove": mgr.remove(b["id"], bool(b.get("delete_files"))); r = {}
                elif p == "/api/limit": mgr.set_limit(float(b.get("kbps", 0)) * 1024); r = {}
                else: return self.send(404, "{}")
                self.send(200, json.dumps(r))
            except Exception as e:
                self.send(400, json.dumps({"error": str(e)}))
    return H

def serve(mgr, port, host="127.0.0.1"):
    return ThreadingHTTPServer((host, port), make_handler(mgr))

EXT_MANIFEST = """{"manifest_version":3,"name":"PyIDM Capture","version":"1.0","description":"Send links and videos to PyIDM (127.0.0.1:__PORT__)",
"permissions":["contextMenus","downloads","notifications"],"key":"__KEY__","host_permissions":["http://127.0.0.1:__PORT__/*"],"background":{"service_worker":"background.js"}}"""
EXT_JS = """importScripts('config.js');const API='http://127.0.0.1:'+PYIDM_PORT+'/api/add';
async function send(url,mode){try{const r=await fetch(API,{method:'POST',headers:{'X-PyIDM-Token':PYIDM_TOKEN},body:JSON.stringify({url,mode})});const j=await r.json();
chrome.notifications.create({type:'basic',iconUrl:'icon.png',title:'PyIDM',message:j.error?('Error: '+j.error):('Added: '+(j.name||url))});}catch(e){
chrome.notifications.create({type:'basic',iconUrl:'icon.png',title:'PyIDM',message:'PyIDM is not running (python idm.py serve)'});}}
chrome.runtime.onInstalled.addListener(()=>{chrome.contextMenus.create({id:'l',title:'Download link with PyIDM',contexts:['link']});
chrome.contextMenus.create({id:'v',title:'Download this page video with PyIDM',contexts:['page','video']});
chrome.contextMenus.create({id:'m',title:'Download media with PyIDM',contexts:['video','audio','image'],documentUrlPatterns:['<all_urls>']});});
chrome.contextMenus.onClicked.addListener((i,t)=>{if(i.menuItemId==='l')send(i.linkUrl);else if(i.menuItemId==='m')send(i.srcUrl);else send(i.pageUrl,'video');});
chrome.downloads.onCreated.addListener(d=>{if(d.url&&/^https?:/.test(d.url)&&d.fileSize>5*1024*1024){chrome.downloads.cancel(d.id);chrome.downloads.erase({id:d.id});send(d.finalUrl||d.url);}});
"""
def write_extension(d, token=None, port=8765):
    import struct, zlib
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "manifest.json"), "w").write(EXT_MANIFEST.replace("__PORT__", str(port)).replace("__KEY__", EXT_KEY))
    fd = os.open(os.path.join(d, "config.js"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # holds the token: keep private
    with os.fdopen(fd, "w") as f: f.write("const PYIDM_PORT=%d;const PYIDM_TOKEN=%s;\n" % (port, json.dumps(token or load_token())))
    open(os.path.join(d, "background.js"), "w").write(EXT_JS)
    def png(w, h, rgb):
        raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
        ch = lambda t, b: struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b) & 0xffffffff)
        return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b"")
    open(os.path.join(d, "icon.png"), "wb").write(png(48, 48, (56, 189, 248)))
    print("Extension written to", d, "\nChrome/Edge: open chrome://extensions, enable Developer mode, Load unpacked, choose that folder.")

def open_app_window(url):
    import subprocess
    cands = [shutil.which(x) for x in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge")]
    cands += [os.path.join(os.environ.get(k, ""), p) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
              for p in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe")]
    for c in cands:
        if c and os.path.exists(c):
            subprocess.Popen([c, "--app=" + url, "--window-size=900,700"]); return True
    import webbrowser; webbrowser.open(url); return False

def main():
    ap = argparse.ArgumentParser(description="PyIDM download manager")
    sp = ap.add_subparsers(dest="cmd")
    s = sp.add_parser("serve"); s.add_argument("--port", type=int, default=8765)
    s.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1", "localhost", "::1"])
    s.add_argument("--dir", default=os.path.expanduser("~/Downloads")); s.add_argument("--max-active", type=int, default=3)
    x = sp.add_parser("extension"); x.add_argument("dir", nargs="?", default="pyidm-extension"); x.add_argument("--port", type=int, default=8765)
    p2 = sp.add_parser("app"); p2.add_argument("--port", type=int, default=8765); p2.add_argument("--dir", default=os.path.expanduser("~/Downloads"))
    g = sp.add_parser("get"); g.add_argument("url"); g.add_argument("-n", type=int, default=8); g.add_argument("-o", default=".")
    t = sp.add_parser("tools", help="show which yt-dlp / ffmpeg PyIDM will use"); t.add_argument("--out", help="write the report to a file")
    a = ap.parse_args()
    if a.cmd == "tools":
        try: import yt_dlp; y = "yt-dlp %s (python package)" % yt_dlp.version.__version__
        except ImportError: p = shutil.which("yt-dlp"); y = "yt-dlp program: %s" % p if p else "yt-dlp: MISSING (pip install yt-dlp)"
        f = find_tool("ffmpeg"); rep = "%s\nffmpeg: %s\n" % (y, f or "MISSING (install ffmpeg)")
        if a.out: open(a.out, "w", encoding="utf-8").write(rep)
        else: print(rep, end="")
        sys.exit(0 if "MISSING" not in rep else 1)
    if a.cmd == "serve":
        m = Manager(a.dir, a.max_active); srv = serve(m, a.port, a.host)
        print("PyIDM running: http://%s:%d  (downloads -> %s)" % (a.host, a.port, a.dir))
        try: srv.serve_forever()
        except KeyboardInterrupt: pass
    elif a.cmd == "extension": write_extension(a.dir, port=a.port)
    elif a.cmd == "app":
        m = Manager(a.dir, 3); srv = serve(m, a.port); threading.Thread(target=srv.serve_forever, daemon=True).start()
        open_app_window("http://127.0.0.1:%d" % a.port); print("PyIDM window opened. Ctrl+C to quit.")
        try:
            while True: time.sleep(1)
        except KeyboardInterrupt: pass
    elif a.cmd == "get":
        m = Manager(a.o, 1, a.n); d = m.add(a.url, a.n)
        try:
            while d.status in ("queued", "downloading"):
                v = d.view(); pc = int(v["done"] * 100 / v["size"]) if v["size"] else 0
                print("\r%s %3d%% %s/s   " % (v["name"][:40], pc, v["speed"]), end="", flush=True); time.sleep(0.5)
        except KeyboardInterrupt: d.stop.set(); print("\npaused; rerun serve to resume"); return
        print("\n%s: %s" % (d.status, d.path if d.status == "completed" else d.error)); sys.exit(0 if d.status == "completed" else 1)
    else: ap.print_help()

if __name__ == "__main__": main()
