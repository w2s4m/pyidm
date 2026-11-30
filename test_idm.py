import os, time, json, hashlib, threading, tempfile, shutil, urllib.request, re, unittest, base64
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
os.environ['PYIDM_HOME'] = tempfile.mkdtemp()
import idm

DATA = os.urandom(3 * 1024 * 1024 + 12345)
class S(BaseHTTPRequestHandler):
    ranges = True; delay = 0
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith("/missing"): self.send_error(404); return
        data = DATA; rng = self.headers.get("Range")
        if self.ranges and rng:
            m = re.match(r"bytes=(\d+)-(\d*)", rng); a = int(m.group(1)); b = int(m.group(2) or len(data) - 1)
            self.send_response(206); self.send_header("Content-Range", "bytes %d-%d/%d" % (a, b, len(data)))
            body = data[a:b + 1]
        else:
            self.send_response(200); body = data
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", 'attachment; filename="test file.bin"'); self.end_headers()
        try:
            for i in range(0, len(body), 65536):
                self.wfile.write(body[i:i + 65536])
                if self.delay: time.sleep(self.delay)
        except Exception: pass
class NoRange(S): ranges = False
class Slow(S): delay = 0.1

def srv(h):
    s = ThreadingHTTPServer(("127.0.0.1", 0), h); threading.Thread(target=s.serve_forever, daemon=True).start(); return s, "http://127.0.0.1:%d/f" % s.server_port
def wait(d, st, t=60):
    e = time.time() + t
    while time.time() < e and d.status not in st: time.sleep(0.1)
    return d.status
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
DSHA = hashlib.sha256(DATA).hexdigest()

class T(unittest.TestCase):
    def setUp(self): self.dir = tempfile.mkdtemp()
    def tearDown(self): shutil.rmtree(self.dir, ignore_errors=True)
    def test_segmented(self):
        s, u = srv(S); m = idm.Manager(self.dir, 3); d = m.add(u, 8)
        self.assertEqual(wait(d, ("completed", "error")), "completed", d.error)
        self.assertEqual(len(d.segs), 8); self.assertEqual(d.name, "test file.bin"); self.assertEqual(sha(d.path), DSHA); s.shutdown()
    def test_no_range_fallback(self):
        s, u = srv(NoRange); m = idm.Manager(self.dir, 3); d = m.add(u, 8)
        self.assertEqual(wait(d, ("completed", "error")), "completed", d.error)
        self.assertEqual(len(d.segs), 1); self.assertEqual(sha(d.path), DSHA); s.shutdown()
    def test_pause_resume(self):
        s, u = srv(Slow); m = idm.Manager(self.dir, 3); d = m.add(u, 4)
        wait(d, ("downloading",)); time.sleep(0.8); m.pause(d.id)
        self.assertEqual(wait(d, ("paused", "completed")), "paused"); time.sleep(0.5)
        self.assertTrue(0 < d.done < len(DATA))
        m.resume(d.id); self.assertEqual(wait(d, ("completed", "error")), "completed", d.error)
        self.assertEqual(sha(d.path), DSHA); s.shutdown()
    def test_resume_after_restart(self):
        s, u = srv(Slow); m = idm.Manager(self.dir, 3); d = m.add(u, 4)
        wait(d, ("downloading",)); time.sleep(0.8); m.pause(d.id); wait(d, ("paused",)); time.sleep(0.5)
        m.save_state(); d.save()
        m2 = idm.Manager(self.dir, 3); self.assertEqual(len(m2.items), 1)
        d2 = list(m2.items.values())[0]; self.assertGreater(d2.done, 0)
        m2.resume(d2.id); self.assertEqual(wait(d2, ("completed", "error")), "completed", d2.error)
        self.assertEqual(sha(d2.path), DSHA); s.shutdown()
    def test_error_404(self):
        s, u = srv(S); m = idm.Manager(self.dir, 3); d = m.add(u.replace("/f", "/missing"))
        self.assertEqual(wait(d, ("completed", "error")), "error"); s.shutdown()
    def test_bad_url_rejected(self):
        m = idm.Manager(self.dir, 3)
        with self.assertRaises(ValueError): m.add("file:///etc/passwd")
    def test_http_api(self):
        s, u = srv(S); m = idm.Manager(self.dir, 3); api = idm.serve(m, 0); threading.Thread(target=api.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % api.server_port; TK = {"X-PyIDM-Token": m.token}
        post = lambda p, b: json.load(urllib.request.urlopen(urllib.request.Request(base + p, json.dumps(b).encode(), headers=TK)))
        lst = lambda: json.load(urllib.request.urlopen(urllib.request.Request(base + "/api/list", headers=TK)))
        page = urllib.request.urlopen(base + "/").read().decode(); self.assertIn("PyIDM", page); self.assertIn(m.token, page)
        r = post("/api/add", {"url": u, "conns": 4})
        for _ in range(100):
            l = lst()
            if l[0]["status"] in ("completed", "error"): break
            time.sleep(0.2)
        self.assertEqual(l[0]["status"], "completed"); post("/api/remove", {"id": r["id"]})
        self.assertEqual(lst(), []); s.shutdown(); api.shutdown()

class HLS(BaseHTTPRequestHandler):
    SEG = [os.urandom(50000) for _ in range(12)]
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/master.m3u8": body = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100\nlow/p.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=900\nhi/p.m3u8\n"
        elif self.path == "/hi/p.m3u8": body = ("#EXTM3U\n" + "".join("#EXTINF:2,\ns%d.ts\n" % i for i in range(12)) + "#EXT-X-ENDLIST\n").encode()
        elif self.path.startswith("/hi/s"): body = self.SEG[int(re.search(r"s(\d+)", self.path).group(1))]
        else: self.send_error(404); return
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

def ftp_server(root):
    from pyftpdlib.authorizers import DummyAuthorizer; from pyftpdlib.handlers import FTPHandler; from pyftpdlib.servers import ThreadedFTPServer
    import logging; logging.disable(logging.CRITICAL)
    a = DummyAuthorizer(); a.add_user("u", "p", root, perm="elr"); H = type("H", (FTPHandler,), {"authorizer": a})
    fs = ThreadedFTPServer(("127.0.0.1", 0), H); threading.Thread(target=fs.serve_forever, daemon=True).start(); return fs

class Ext(unittest.TestCase):
    def setUp(self): self.dir = tempfile.mkdtemp()
    def tearDown(self): shutil.rmtree(self.dir, ignore_errors=True)
    def test_hls(self):
        s = ThreadingHTTPServer(("127.0.0.1", 0), HLS); threading.Thread(target=s.serve_forever, daemon=True).start()
        m = idm.Manager(self.dir, 3); d = m.add("http://127.0.0.1:%d/master.m3u8" % s.server_port)
        self.assertEqual(wait(d, ("completed", "error")), "completed", d.error)
        self.assertEqual(open(d.path, "rb").read(), b"".join(HLS.SEG)); self.assertTrue(d.path.endswith(".ts")); s.shutdown()
    def test_ftp(self):
        root = tempfile.mkdtemp(); open(os.path.join(root, "a.bin"), "wb").write(DATA); fs = ftp_server(root)
        m = idm.Manager(self.dir, 3); d = m.add("ftp://u:p@127.0.0.1:%d/a.bin" % fs.address[1])
        self.assertEqual(wait(d, ("completed", "error")), "completed", d.error); self.assertEqual(sha(d.path), DSHA)
    def test_ftp_resume(self):
        root = tempfile.mkdtemp(); open(os.path.join(root, "a.bin"), "wb").write(DATA); fs = ftp_server(root)
        m = idm.Manager(self.dir, 3); d = m.add("ftp://u:p@127.0.0.1:%d/a.bin" % fs.address[1]); d.limit = 600000
        wait(d, ("downloading",)); time.sleep(1.5); m.pause(d.id); wait(d, ("paused", "completed")); self.assertEqual(d.status, "paused")
        self.assertTrue(0 < d.done < len(DATA)); d.limit = 0; m.resume(d.id)
        self.assertEqual(wait(d, ("completed", "error")), "completed", d.error); self.assertEqual(sha(d.path), DSHA)
    def test_schedule(self):
        s, u = srv(S); m = idm.Manager(self.dir, 3); d = m.add(u, 2, start_at=time.time() + 3)
        time.sleep(1.5); self.assertEqual(d.status, "queued")
        self.assertEqual(wait(d, ("completed", "error")), "completed", d.error); s.shutdown()
    def test_video_mode_yt_dlp(self):
        import importlib.util
        if not (shutil.which("yt-dlp") or importlib.util.find_spec("yt_dlp")): self.skipTest("yt-dlp missing")
        s, u = srv(S); m = idm.Manager(self.dir, 3); d = m.add(u + ".bin", mode="video")
        self.assertEqual(wait(d, ("completed", "error"), 60), "completed", d.error); self.assertGreater(os.path.getsize(d.path), 1000000); s.shutdown()

    def test_find_tool_bundled_first(self):
        import stat
        b = os.path.join(os.path.dirname(os.path.abspath(idm.__file__)), "bin"); made = not os.path.isdir(b); os.makedirs(b, exist_ok=True)
        f = os.path.join(b, "fakeffx"); open(f, "w").write("x")
        try: self.assertEqual(idm.find_tool("fakeffx"), f)
        finally:
            os.remove(f)
            if made: os.rmdir(b)
        self.assertIsNone(idm.find_tool("definitely-not-a-tool-xyz"))

    # ---- security
    def start_api(self):
        m = idm.Manager(self.dir, 3); api = idm.serve(m, 0); threading.Thread(target=api.serve_forever, daemon=True).start()
        return m, api, api.server_port
    def req(self, port, path, method="GET", body=None, headers=None, host=None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10); h = dict(headers or {})
        c.putrequest(method, path, skip_host=True); c.putheader("Host", host or "127.0.0.1:%d" % port)
        if body is not None: h["Content-Length"] = str(len(body))
        for k, v in h.items(): c.putheader(k, v)
        c.endheaders(body)
        r = c.getresponse(); data = r.read(); out = (r.status, dict((k.lower(), v) for k, v in r.getheaders()), data); c.close(); return out
    def test_token_required_everywhere(self):
        m, api, p = self.start_api()
        self.assertEqual(self.req(p, "/api/list")[0], 401)
        self.assertEqual(self.req(p, "/api/list", headers={"X-PyIDM-Token": "wrong"})[0], 401)
        for path in ("/api/add", "/api/pause", "/api/resume", "/api/remove", "/api/limit"):
            self.assertEqual(self.req(p, path, "POST", b"{}")[0], 401, path)
            self.assertEqual(self.req(p, path, "POST", b"{}", {"X-PyIDM-Token": "x" * 40})[0], 401, path)
        self.assertEqual(self.req(p, "/api/list", headers={"X-PyIDM-Token": m.token})[0], 200); api.shutdown()
    def test_bad_origin_rejected(self):
        m, api, p = self.start_api(); T = {"X-PyIDM-Token": m.token}
        for o in ("https://evil.example", "http://127.0.0.1:1", "http://localhost.evil.com", "null", "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"):
            self.assertEqual(self.req(p, "/api/list", headers=dict(T, Origin=o))[0], 403, o)
            self.assertEqual(self.req(p, "/api/add", "POST", b'{"url":"http://x/y"}', dict(T, Origin=o))[0], 403, o)
            self.assertEqual(self.req(p, "/api/add", "OPTIONS", headers={"Origin": o})[0], 403, o)
            self.assertEqual(self.req(p, "/", headers={"Origin": o})[0], 403, o)
        self.assertEqual(len(m.items), 0); api.shutdown()
    def test_bad_host_rejected(self):
        m, api, p = self.start_api(); T = {"X-PyIDM-Token": m.token}
        for h in ("evil.example", "evil.example:%d" % p, "127.0.0.1.evil.com:%d" % p, "localhost:9999", "10.0.0.5:%d" % p):
            self.assertEqual(self.req(p, "/", host=h)[0], 403, h)
            self.assertEqual(self.req(p, "/api/list", headers=T, host=h)[0], 403, h)
        for h in ("127.0.0.1:%d" % p, "localhost:%d" % p): self.assertEqual(self.req(p, "/", host=h)[0], 200, h)
        api.shutdown()
    def test_no_wildcard_cors(self):
        m, api, p = self.start_api(); T = {"X-PyIDM-Token": m.token}
        for path, hd in (("/", {}), ("/api/list", T), ("/nope", {})):
            st, h, _ = self.req(p, path, headers=hd); self.assertNotEqual(h.get("access-control-allow-origin"), "*")
        st, h, _ = self.req(p, "/api/list", headers=T); self.assertNotIn("access-control-allow-origin", h); api.shutdown()
    def test_ui_flow(self):
        m, api, p = self.start_api(); o = "http://127.0.0.1:%d" % p
        st, h, body = self.req(p, "/", headers={"Origin": o}); self.assertEqual(st, 200)
        tk = re.search(r"TK='([^']+)'", body.decode()).group(1); s, u = srv(S)
        st, h, b = self.req(p, "/api/add", "POST", json.dumps({"url": u}).encode(), {"X-PyIDM-Token": tk, "Origin": o})
        self.assertEqual(st, 200); self.assertEqual(h["access-control-allow-origin"], o)
        d = list(m.items.values())[0]; self.assertEqual(wait(d, ("completed", "error")), "completed", d.error); s.shutdown(); api.shutdown()
    def test_extension_flow(self):
        ext = os.path.join(self.dir, "ext"); m, api, p = self.start_api()
        idm.write_extension(ext, token=m.token, port=p)
        j = json.load(open(os.path.join(ext, "manifest.json"))); self.assertEqual(j["manifest_version"], 3)
        self.assertIn("127.0.0.1:%d" % p, j["host_permissions"][0])
        h = hashlib.sha256(base64.b64decode(j["key"])).hexdigest()[:32]
        self.assertEqual("".join(chr(97 + int(c, 16)) for c in h), idm.EXT_ID)
        cfg = open(os.path.join(ext, "config.js")).read(); tk = json.loads(re.search(r'PYIDM_TOKEN=("[^"]+")', cfg).group(1))
        self.assertEqual(tk, m.token); self.assertEqual(oct(os.stat(os.path.join(ext, "config.js")).st_mode & 0o777), "0o600")
        self.assertIn("importScripts('config.js')", open(os.path.join(ext, "background.js")).read())
        eo = "chrome-extension://" + idm.EXT_ID
        st, h, _ = self.req(p, "/api/add", "OPTIONS", headers={"Origin": eo, "Access-Control-Request-Headers": "x-pyidm-token"})
        self.assertEqual(st, 204); self.assertEqual(h["access-control-allow-origin"], eo); self.assertIn("x-pyidm-token", h["access-control-allow-headers"].lower())
        s, u = srv(S)
        st, h, b = self.req(p, "/api/add", "POST", json.dumps({"url": u}).encode(), {"X-PyIDM-Token": tk, "Origin": eo}); self.assertEqual(st, 200, b)
        d = list(m.items.values())[0]; self.assertEqual(wait(d, ("completed", "error")), "completed", d.error)
        self.assertEqual(self.req(p, "/api/add", "POST", b"{}", {"Origin": eo})[0], 401); s.shutdown(); api.shutdown()
    def test_token_file(self):
        t = idm.load_token(); self.assertGreaterEqual(len(t), 32); self.assertEqual(t, idm.load_token())
        self.assertEqual(oct(os.stat(os.path.join(idm.home_dir(), "token")).st_mode & 0o777), "0o600")
    def test_paths_confined(self):
        self.assertEqual(idm.safe_name(".."), "download"); self.assertEqual(idm.safe_name("../../etc/passwd"), "passwd")
        self.assertEqual(idm.safe_name("..%2F..%2Fevil.sh"), "evil.sh"); self.assertEqual(idm.safe_name("C:\\windows\\x.exe"), "x.exe")
        self.assertFalse(idm.within(self.dir, os.path.join(self.dir, "..", "x"))); self.assertTrue(idm.within(self.dir, os.path.join(self.dir, "a", "b")))
        class Evil(S):
            def do_GET(self):
                self.send_response(200); self.send_header("Content-Length", "1000")
                self.send_header("Content-Disposition", 'attachment; filename="../../evil.txt"'); self.end_headers(); self.wfile.write(b"x" * 1000)
        s, u = srv(Evil); dl = os.path.join(self.dir, "dl"); m = idm.Manager(dl, 3); d = m.add(u)
        self.assertEqual(wait(d, ("completed", "error")), "completed", d.error)
        self.assertTrue(idm.within(dl, d.path)); self.assertFalse(os.path.exists(os.path.join(self.dir, "evil.txt"))); s.shutdown()
        outside = os.path.join(self.dir, "keep.txt"); open(outside, "w").write("x")
        d.path = outside; d.status = "completed"; m.remove(d.id, delete_files=True); self.assertTrue(os.path.exists(outside))
        open(os.path.join(dl, ".idm_state"), "w").write(os.path.join(self.dir, "x.idm") + "\n")
        self.assertEqual(len(idm.Manager(dl, 3).items), 0)


class GuiSmoke(unittest.TestCase):
    def test_window_opens(self):
        try: from PySide6 import QtWidgets
        except ImportError: self.skipTest("PySide6 not installed")
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import pyidm_gui
        app, w, _ = pyidm_gui.run_gui()
        self.assertTrue(w.isVisible()); self.assertIn("PyIDM", w.windowTitle()); w.close()

if __name__ == "__main__": unittest.main(verbosity=2)
