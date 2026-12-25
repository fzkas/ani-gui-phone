"""ani-cli's history and our episode progress (same files as the desktop ani-gui)."""
import os
import re
import shutil
import threading
from pathlib import Path

WATCHED = 0.85  # leaves room for ending credits and previews
LOCK = threading.RLock()  # held while any of these files change


def is_al(s):
    return re.fullmatch(r"[0-9]+", s) is not None


def is_ep(s):
    return re.fullmatch(r"[0-9]+(\.[0-9]+)?", s) is not None


def _state():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")


def _history_file():
    return Path(os.environ.get("ANI_CLI_HIST_DIR") or _state() / "ani-cli") / "ani-hsts"


def _show_dir(al):
    return _state() / "ani-gui/progress" / al


# -- history: lines are "episode<TAB>al:ID<TAB>title", newest last

def _line_al(line):
    fields = line.split("\t")
    return fields[1].removeprefix("al:").split(":")[0] if len(fields) > 1 else None


def parse_history(text):
    out = []
    for line in reversed(text.splitlines()):
        fields, al = line.split("\t"), _line_al(line)
        if len(fields) >= 3 and is_al(al) and is_ep(fields[0]):
            out.append({"al": al, "title": fields[2], "ep": fields[0]})
    return out


def history():
    try:
        return parse_history(_history_file().read_text(errors="replace"))
    except FileNotFoundError:
        return []


def without_show(text, al):
    return "".join(l for l in text.splitlines(keepends=True) if _line_al(l) != al)


def remove_show(al):
    file = _history_file()
    with LOCK:
        if file.exists():
            old = file.read_text()
            new = without_show(old, al)
            if new != old:
                tmp = file.with_name("ani-hsts.ani-gui")
                tmp.write_text(new)
                tmp.replace(file)
        if _show_dir(al).exists():
            shutil.rmtree(_show_dir(al))


# -- progress: progress/<anilist id>/<episode> holds "position duration reason"

def _parse_progress(text):
    try:
        pos, dur = map(float, text.split()[:2])
    except ValueError:
        return None
    return {"pos": pos, "dur": dur} if dur > 0 else None


def watched(p):
    return p["pos"] / p["dur"] >= WATCHED


def resume(p):
    """Where to resume, slightly earlier to catch the thread again."""
    return p["pos"] - 3 if p["pos"] > 15 and not watched(p) else None


def show_progress(al):
    out = {}
    if _show_dir(al).is_dir():
        for f in _show_dir(al).iterdir():
            if is_ep(f.name) and (p := _parse_progress(f.read_text())):
                out[f.name] = {**p, "when": f.stat().st_mtime}
    return out


def newly_watched(al, ep, pos, dur):
    before = show_progress(al).get(ep)
    return watched({"pos": pos, "dur": dur}) and not (before and watched(before))


def save_progress(al, title, ep, pos, dur, reason):
    with LOCK:
        folder = _show_dir(al)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "title").write_text(title)
        tmp = folder / (ep + ".new")
        tmp.write_text(f"{pos:.1f} {dur:.1f} {reason}\n")
        tmp.replace(folder / ep)


def _latest_played():
    root, out = _state() / "ani-gui/progress", []
    for folder in root.iterdir() if root.is_dir() else ():
        played = show_progress(folder.name) if is_al(folder.name) else None
        if played and (folder / "title").exists():
            ep, p = max(played.items(), key=lambda i: i[1]["when"])
            out.append({"al": folder.name, "title": (folder / "title").read_text(),
                        "ep": ep, "progress": p})
    return out


def merge(hist, latest):
    """Half-watched shows first, then the rest of the history."""
    def current(l):
        # ani-cli may have moved on in the terminal since.
        passed = any(h["al"] == l["al"] and float(h["ep"]) >= float(l["ep"]) for h in hist)
        return resume(l["progress"]) is not None and not passed
    out = sorted(filter(current, latest), key=lambda l: -l["progress"]["when"])
    half = {l["al"] for l in out}
    return out + [{**h, "progress": None} for h in hist if h["al"] not in half]


def continue_watching():
    return merge(history(), _latest_played())


def show_state(al, eps):
    """What the episode list needs: seen episodes, progress and what to watch next."""
    state = next((c for c in continue_watching() if c["al"] == al), None)
    progress = show_progress(al)
    last = next((h["ep"] for h in history() if h["al"] == al), None)
    seen_to = eps.index(last) if last in eps else -1
    out = []
    for i, ep in enumerate(eps):
        p = progress.get(ep)
        start = resume(p) if p else None
        out.append({"ep": ep, "start": start,
                    "fraction": p["pos"] / p["dur"] if start is not None else 0,
                    "seen": start is None and (i <= seen_to or bool(p and watched(p)))})
    return {"episodes": out, "next": next_episode(eps, state), "listed": state is not None}


def next_episode(eps, state):
    if not eps:
        return None
    if not state or state["ep"] not in eps:
        return eps[0]
    i = eps.index(state["ep"])
    return eps[i if state["progress"] else min(i + 1, len(eps) - 1)]
