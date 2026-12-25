import json
import math
import threading
import traceback
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import parse_qs, urlsplit

import bridge
import store
import stream
import updates
from errors import BadRequest, UserError
from version import VERSION

TYPES = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8",
         "css": "text/css; charset=utf-8", "png": "image/png", "woff2": "font/woff2",
         "webmanifest": "application/manifest+json"}
CSP = ("default-src 'self'; img-src 'self' https://s4.anilist.co; media-src 'self' blob:; "
       "connect-src 'self' https://graphql.anilist.co; worker-src 'self' blob:; "
       "frame-ancestors 'none'; base-uri 'none'")


# -- What the page sends reaches file names and a shell, so it is checked.

def al_of(data):
    al = data.get("al")
    if not isinstance(al, str) or not store.is_al(al):
        raise BadRequest("al")
    return al


def show_of(data):
    al, title, anime_id = al_of(data), data.get("title"), data.get("id")
    if not isinstance(title, str) or not 0 < len(title) < 500 or not title.isprintable():
        raise BadRequest("title")
    if anime_id is not None and not (isinstance(anime_id, str)
                                     and bridge.ANIME_ID.fullmatch(anime_id)
                                     and anime_id.split(":")[0] == al):
        raise BadRequest("id")
    return {"al": al, "title": title, "id": anime_id}


def found_show_of(data):
    show = show_of(data)
    if show["id"] is None:
        raise BadRequest("id")
    return show


def ep_of(data):
    ep = data.get("ep")
    if not isinstance(ep, str) or not store.is_ep(ep):
        raise BadRequest("ep")
    return ep


def seconds_of(data, name):
    value = data.get(name)
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise BadRequest(name)
    return value


# -- API: each takes the request's JSON and returns the answer's.

def api_home(_):
    return store.continue_watching()


def api_search(data):
    query = data.get("query")
    if not isinstance(query, str) or not 0 < len(query) <= 200:
        raise BadRequest("query")
    return bridge.search(query)


def api_open(data):
    show = show_of(data)
    if show["id"] is None:
        show = bridge.find(show["al"], show["title"])
    return {"show": show, **store.show_state(show["al"], bridge.episodes(show["id"]))}


def api_state(data):
    eps = data.get("eps")
    if not isinstance(eps, list):
        raise BadRequest("eps")
    return store.show_state(al_of(data), [ep_of({"ep": ep}) for ep in eps])


def api_play(data):
    links = bridge.links(found_show_of(data)["id"], ep_of(data), data.get("dub") is True)
    sources = []
    for link in bridge.rank(links, str(data.get("quality"))):
        sid = stream.add(link)
        sources.append({"name": f"{link['height'] or '?'}p from {link['server'][:16]}",
                        "hls": link["hls"],
                        "url": f"/m/{sid}" if link["hls"] else stream.local(sid, link["url"]),
                        "sub": f"/s/{sid}" if link["sub"] else None})
    return sources


def api_progress(data):
    show, ep = found_show_of(data), ep_of(data)
    pos, dur = seconds_of(data, "pos"), seconds_of(data, "dur")
    if dur == 0:
        raise BadRequest("dur")
    with store.LOCK:
        # History first: if that fails, the next report tries it again.
        if store.newly_watched(show["al"], ep, pos, dur):
            bridge.mark_watched(show["id"], show["title"], ep)
        store.save_progress(show["al"], show["title"], ep, pos, dur,
                            "eof" if data.get("ended") is True else "playing")
    return {}


def api_remove(data):
    store.remove_show(al_of(data))
    return {}


API = {"home": api_home, "search": api_search, "open": api_open, "state": api_state,
       "play": api_play, "progress": api_progress, "remove": api_remove,
       "check-update": lambda _: updates.check(), "install-update": lambda _: updates.install(),
       "quit": lambda _: {}}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *_):
        pass

    def trusted(self):
        """Refuses other websites open in the same browser."""
        port = self.server.server_port
        return (self.headers.get("Host") in (f"localhost:{port}", f"127.0.0.1:{port}")
                and self.headers.get("Sec-Fetch-Site", "none") in ("same-origin", "none"))

    def reply(self, code, body, kind, **headers):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-cache")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def json(self, code, value):
        self.reply(code, json.dumps(value).encode(), "application/json")

    def do_POST(self):
        length = self.headers.get("Content-Length", "")
        if (not self.trusted() or not length.isdecimal() or int(length) > 200_000
                or self.headers.get("Content-Type") != "application/json"):
            self.close_connection = True
            return self.json(403, {"error": "refused"})
        body = self.rfile.read(int(length))
        name = self.path.removeprefix("/api/")
        try:
            data = json.loads(body)
            if name not in API or not isinstance(data, dict):
                raise BadRequest(name)
            code, answer = 200, API[name](data)
        except UserError as e:
            code, answer = 502, {"error": str(e)}
        except (BadRequest, json.JSONDecodeError) as e:
            code, answer = 400, {"error": f"Bad request ({e})"}
        except Exception as e:
            traceback.print_exc()
            code, answer = 500, {"error": f"ani-gui has a bug: {type(e).__name__}: {e}"}
        self.json(code, answer)
        if code == 200 and name in ("quit", "install-update"):
            self.server.restart = name == "install-update"
            # Waits for serve_forever, which must not wait for this request.
            threading.Thread(target=self.server.shutdown).start()

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/ping":
            return self.json(200, {"app": "ani-gui", "version": VERSION})
        parts = path.split("/")[1:]
        # The icon on the home screen counts as another site; pages are harmless.
        if parts[0] in ("m", "p", "s") and not self.trusted():
            return self.json(403, {"error": "refused"})
        try:
            if parts[0] == "m":
                self.reply(200, stream.master(parts[1]).encode(), "application/vnd.apple.mpegurl")
            elif parts[0] == "s":
                self.reply(200, stream.subtitles(parts[1]).encode(), "text/vtt; charset=utf-8")
            elif parts[0] == "p":
                self.proxy(parts[1], stream.resolve(*parts[1:4]))
            else:
                self.static(path)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True  # the player skipped ahead
        except (KeyError, IndexError, TypeError, ValueError):
            self.json(404, {"error": "not found"})
        except urllib.error.HTTPError as e:
            self.json(e.code if e.code in (404, 416) else 502, {"error": f"HTTP {e.code}"})
        except OSError as e:
            self.json(502, {"error": str(e)})

    def static(self, path):
        name = path.lstrip("/") or "index.html"
        kind = TYPES.get(name.rpartition(".")[2])
        file = files("web") / name if kind and "/" not in name else None
        if not file or not file.is_file():
            raise KeyError(name)
        self.reply(200, file.read_bytes(), kind, Content_Security_Policy=CSP)

    def proxy(self, sid, url):
        with stream.fetch(sid, url, self.headers.get("Range")) as r:
            first = r.read(65536)
            if first.startswith(b"#EXTM3U"):
                text = (first + r.read(20_000_000)).decode("utf-8", "replace")
                body = stream.rewrite(sid, text, r.url).encode()
                return self.reply(200, body, "application/vnd.apple.mpegurl")
            self.send_response(r.status)
            self.send_header("Content-Type", "video/mp4" if ".mp4" in url else "video/mp2t")
            for name in ("Content-Length", "Content-Range", "Accept-Ranges"):
                if r.headers.get(name):
                    self.send_header(name, r.headers[name])
            if not r.headers.get("Content-Length"):
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            try:
                while first:
                    self.wfile.write(first)
                    first = r.read(65536)
            except OSError:
                # Headers are out, so cutting the connection is the only signal left.
                self.close_connection = True


class Server(ThreadingHTTPServer):
    daemon_threads = True
    restart = False  # set when an update was installed

    def __init__(self, port):
        super().__init__(("127.0.0.1", port), Handler)
