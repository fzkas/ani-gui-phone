"""Over-the-air updates from the project's GitHub releases.

Every release carries ani-gui.pyz and an update.json naming its version and
checksum. Whoever controls the GitHub repository controls the updates.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

from errors import UserError
from version import REPO, VERSION

# The variable is for trying out an update before releasing it.
RELEASES = os.environ.get("ANI_GUI_RELEASES") or f"https://github.com/{REPO}/releases"
MAX_SIZE = 20_000_000
INSTALLING = threading.Lock()


def _number(version):
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version, re.ASCII):
        raise UserError("The update information is damaged.")
    return tuple(map(int, version.split(".")))


def _get(path):
    try:
        with urllib.request.urlopen(f"{RELEASES}/{path}", timeout=20) as r:
            data = r.read(MAX_SIZE + 1)
    except urllib.error.HTTPError as e:
        raise UserError("No updates have been published yet." if e.code == 404
                        else f"The update server answered with an error ({e.code}).") from None
    except OSError:
        raise UserError("Couldn't reach the update server. Check your connection.") from None
    if len(data) > MAX_SIZE:
        raise UserError("The update is too large to be right.")
    return data


def check():
    try:
        latest = json.loads(_get("latest/download/update.json"))
        version, sha256, notes = latest["version"], latest["sha256"], latest["notes"]
    except (ValueError, KeyError, TypeError):
        raise UserError("The update information is damaged.") from None
    return {"current": VERSION, "version": version, "sha256": sha256, "notes": notes,
            "available": _number(version) > _number(VERSION)}


def install():
    """Replaces the running file. The caller restarts it."""
    app = Path(sys.argv[0]).resolve()
    if app.suffix != ".pyz":
        raise UserError("Only the packed ani-gui.pyz can update itself.")
    with INSTALLING:
        latest = check()
        if not latest["available"]:
            raise UserError("This is already the newest version.")
        version = latest["version"]
        data = _get(f"download/v{version}/ani-gui.pyz")
        if hashlib.sha256(data).hexdigest() != latest["sha256"]:
            raise UserError("The download was damaged. Try again.")
        new = app.with_name("ani-gui.new.pyz")
        try:
            new.write_bytes(data)
            # Starting it once shows that it works with this phone's Python.
            trial = subprocess.run([sys.executable, str(new), "--version"], timeout=30,
                                   capture_output=True, text=True)
            if trial.returncode or trial.stdout.strip() != version:
                raise UserError("The update doesn't run on this phone, so nothing was changed.")
            new.chmod(app.stat().st_mode)
            new.replace(app)
        except subprocess.TimeoutExpired:
            raise UserError("The update doesn't run on this phone, so nothing was changed.") from None
        finally:
            new.unlink(missing_ok=True)
    return {"version": version}
