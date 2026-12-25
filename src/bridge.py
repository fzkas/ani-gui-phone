"""Runs the installed ani-cli's own functions.

Everything up to its "# searching" marker (setup and functions) runs unmodified,
then a few lines of ours call those functions, so fixes from `ani-cli -U` apply.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import store
from errors import UserError

MARK = "@@ani-gui@@"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(.|\x1b[^\[(]|\r")
ANIME_ID = re.compile(r"\d+:[\w-]+:\d*", re.ASCII)


def build_script(source, body):
    setup, marker, _ = source.partition("\n# searching\n")
    if not marker:
        raise UserError("This ani-cli version is not supported (its script layout changed).")
    return f"{setup}\necho '{MARK}'\n{body}\n"


def last_line(text):
    lines = [l.strip() for l in ANSI.sub("\n", text).splitlines() if l.strip()]
    return lines[-1] if lines else ""


def run(body, **env):
    path = shutil.which("ani-cli")
    if not path:
        raise UserError("ani-cli is not installed. Run: pkg install ani-cli")
    script = build_script(Path(path).read_text(), body)
    # Neither the menus nor a player are reached; these skip the checks for them.
    env = {**os.environ, "TERM": os.environ.get("TERM") or "xterm",
           "ANI_CLI_MENU": "true", "ANI_CLI_PLAYER": "debug", **env}
    try:
        p = subprocess.run(["sh", "-c", script, "ani-cli"], env=env, timeout=90,
                           stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, errors="replace")
    except subprocess.TimeoutExpired:
        raise UserError("The anime site took too long to answer.") from None
    if p.returncode:
        raise UserError(last_line(p.stderr) or "ani-cli failed.")
    return p.stdout.partition(MARK + "\n")[2]


def parse_results(text):
    """Lines are 'anilist:show:mal<TAB>title'."""
    out = []
    for line in text.splitlines():
        anime_id, _, title = line.partition("\t")
        if title and ANIME_ID.fullmatch(anime_id):
            out.append({"id": anime_id, "al": anime_id.split(":")[0], "title": title})
    return out


def search(query):
    return parse_results(run('_r=$(miruro_search "$G_ARG") || exit 1; printf "%s\\n" "$_r"',
                             G_ARG=query))


def episodes(anime_id):
    text = run('_r=$(miruro_episodes "$G_ARG") || exit 1; printf "%s\\n" "$_r"', G_ARG=anime_id)
    return [e for e in text.split() if store.is_ep(e)]


def find(al, title):
    """History only has the AniList id, so look up the provider's current id."""
    for anime in search(title):
        if anime["al"] == al:
            return anime
    raise UserError(f"“{title}” is no longer listed by the provider.")


def parse_links(text):
    """Lines are 'QUALITY SERVER >URL|referer|origin|hls|audio|subtitles'."""
    out = []
    for line in text.splitlines():
        head, _, rest = line.partition(" >")
        quality, _, server = head.partition(" ")
        fields = rest.split("|")
        if len(fields) != 6 or not fields[0].startswith("https://"):
            continue
        height = re.match(r"\d+", quality)
        out.append({"height": int(height[0]) if height else 0, "server": server,
                    "url": fields[0], "referer": fields[1], "origin": fields[2],
                    "hls": fields[3] == "1", "audio": fields[4], "sub": fields[5]})
    return out


def rank(links, quality):
    """Best match first; the rest stay as fallbacks. Quality is a height or 'best'.

    Like ani-cli, a link with subtitles beats one of the same quality without.
    """
    limit = int(quality) if quality.isdigit() else 1 << 30

    def key(link):
        over = link["height"] > limit
        return over, link["height"] if over else -link["height"], not link["sub"]
    return sorted(links, key=key)


def links(anime_id, ep, dub):
    text = run('anime_id=$G_ID; miruro_media "$G_EP" "$mode" || die "No sources found for $mode."\n'
               'printf "%s\\n" "$links"',
               G_ID=anime_id, G_EP=ep, ANI_CLI_MODE="dub" if dub else "sub")
    found = parse_links(text)
    if not found:
        raise UserError("No playable sources found.")
    return found


def mark_watched(anime_id, title, ep):
    run("anime_id=$G_ID anime_title=$G_TITLE ep_no=$G_EP; update_history",
        G_ID=anime_id, G_TITLE=title, G_EP=ep)
