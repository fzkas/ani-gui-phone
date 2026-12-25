"""Passes video through: browsers can't send the headers the streams require."""
import base64
import hashlib
import hmac
import ipaddress
import re
import secrets
import threading
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")  # as ani-cli sends
KEY = secrets.token_bytes(32)
SOURCES = {}  # id -> link; an episode adds about 20, and old ones are dropped
MAX_SOURCES = 200
LOCK = threading.Lock()


def allowed(url):
    """Only public https hosts, so a playlist can't point back into the phone."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.hostname == "localhost":
        return False
    try:
        return ipaddress.ip_address(parts.hostname).is_global
    except ValueError:
        return "." in parts.hostname


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise urllib.error.URLError("redirect refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(Redirects)


def add(link):
    sid = secrets.token_urlsafe(9)
    with LOCK:
        SOURCES[sid] = link
        while len(SOURCES) > MAX_SOURCES:
            del SOURCES[next(iter(SOURCES))]
    return sid


def _sign(sid, url):
    return hmac.new(KEY, f"{sid} {url}".encode(), hashlib.sha256).hexdigest()[:20]


def local(sid, url):
    """Our address for a remote one. Signed, so this is no open proxy."""
    return f"/p/{sid}/{_sign(sid, url)}/{base64.urlsafe_b64encode(url.encode()).decode()}"


def resolve(sid, signature, encoded):
    url = base64.urlsafe_b64decode(encoded).decode()
    if sid not in SOURCES or not hmac.compare_digest(signature, _sign(sid, url)):
        raise KeyError(sid)
    return url


def fetch(sid, url, byte_range=None):
    if not allowed(url):
        raise urllib.error.URLError("address refused")
    link = SOURCES[sid]
    headers = {"User-Agent": AGENT}
    for name, value in (("Referer", link["referer"]), ("Origin", link["origin"]),
                        ("Range", byte_range)):
        if value:
            headers[name] = value
    return OPENER.open(urllib.request.Request(url, headers=headers), timeout=20)


def rewrite(sid, playlist, base):
    """Points every address in an HLS playlist at this server."""
    def here(url):
        return local(sid, urljoin(base, url))
    out = []
    for line in playlist.splitlines():
        if line.startswith("#"):
            line = re.sub(r'URI="([^"]+)"',
                          lambda m: m[0] if m[1].startswith("data:") else f'URI="{here(m[1])}"', line)
        elif line.strip():
            line = here(line.strip())
        out.append(line)
    return "\n".join(out) + "\n"


def master(sid):
    """Joins the separate video and audio playlists."""
    link = SOURCES[sid]
    lines, group = ["#EXTM3U"], ""
    if link["audio"]:
        lines.append('#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Audio",DEFAULT=YES,'
                     f'AUTOSELECT=YES,URI="{local(sid, link["audio"])}"')
        group = ',AUDIO="a"'
    lines += [f"#EXT-X-STREAM-INF:BANDWIDTH=4000000{group}", local(sid, link["url"])]
    return "\n".join(lines) + "\n"


# -- subtitles

def _seconds(stamp):
    h, m, s = stamp.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _stamp(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def _ass_rows(text, section, kind):
    """The rows of one kind in a section, as dicts named by its Format line."""
    current, fields = "", []
    for line in text.splitlines():
        if line.startswith("["):
            current = line.strip().lower()
        elif current == section:
            name, _, rest = line.partition(":")
            if name == "Format":
                fields = [f.strip() for f in rest.split(",")]
            elif name == kind and fields:
                # The last field, the text, may contain commas itself.
                yield dict(zip(fields, (v.strip() for v in rest.split(",", len(fields) - 1))))


def _ass_text(raw):
    text = re.sub(r"\{[^}]*\}", "", raw).replace("\\h", " ")
    lines = (line.strip() for line in re.split(r"\\[Nn]", text))
    text = "\n".join(line for line in lines if line)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def ass_to_vtt(text):
    """Text, line breaks and rough position; browsers can't show full ASS styling."""
    align = {s.get("Name"): s.get("Alignment") for s in _ass_rows(text, "[v4+ styles]", "Style")}
    cues = set()  # layered effects repeat a line; a set keeps one
    for row in _ass_rows(text, "[events]", "Dialogue"):
        raw = row.get("Text", "")
        words = _ass_text(raw)
        if not words or re.search(r"\\p[1-9]", raw):  # \p marks a drawing
            continue
        # Alignment follows the number pad: 7-9 is the top row, 4-6 the middle.
        tag = re.search(r"\\an([1-9])", raw)
        at = tag[1] if tag else align.get(row.get("Style")) or "2"
        place = " line:5%" if at in "789" else " line:45%" if at in "456" else ""
        try:
            start, end = _seconds(row["Start"]), _seconds(row["End"])
        except (KeyError, ValueError):
            continue
        if end > start:
            cues.add((start, end, place, words))
    body = "\n\n".join(f"{_stamp(start)} --> {_stamp(end)}{place}\n{words}"
                       for start, end, place, words in sorted(cues))
    return f"WEBVTT\n\n{body}\n"


def subtitles(sid):
    with fetch(sid, SOURCES[sid]["sub"]) as r:
        text = r.read(20_000_000).decode("utf-8-sig", "replace")
    text = text.replace("\r\n", "\n")
    if text.startswith("WEBVTT"):
        return text
    if "[Script Info]" in text[:2000]:
        return ass_to_vtt(text)
    # SRT differs from WebVTT in its header and decimal commas.
    return "WEBVTT\n\n" + re.sub(r"(\d\d:\d\d),(\d\d\d)", r"\1.\2", text)
