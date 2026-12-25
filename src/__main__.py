"""ani-gui for Android: a touch interface for ani-cli, served to the phone's browser."""
import argparse
import errno
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from server import Server
from version import VERSION


def open_browser(url):
    for tool in ("termux-open-url", "xdg-open"):
        if shutil.which(tool):
            subprocess.Popen([tool, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return


def already_running(url):
    try:
        with urllib.request.urlopen(url + "/api/ping", timeout=3) as r:
            return json.load(r).get("app") == "ani-gui"
    except (OSError, ValueError):
        return False


def setup():
    """Installs the `ani-gui` command and a Termux:Widget shortcut."""
    prefix = os.environ.get("PREFIX", "")
    if "com.termux" not in prefix:
        sys.exit("--setup is for Termux on Android.")
    home = Path.home()
    app = home / ".local/share/ani-gui/ani-gui.pyz"
    app.parent.mkdir(parents=True, exist_ok=True)
    source = Path(sys.argv[0]).resolve()
    if source != app:
        shutil.copyfile(source, app)
    script = f'#!{prefix}/bin/sh\nexec "{prefix}/bin/python" "{app}" "$@"\n'
    for file in (Path(prefix) / "bin/ani-gui", home / ".shortcuts/tasks/ani-gui"):
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        file.write_text(script)
        file.chmod(0o700)
    print("Installed. Start it with: ani-gui")
    if not shutil.which("ani-cli"):
        print("ani-cli is still missing. Run: pkg install ani-cli")


def main():
    parser = argparse.ArgumentParser(prog="ani-gui", description=__doc__)
    parser.add_argument("--setup", action="store_true", help=setup.__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--port", type=int, default=8421)
    parser.add_argument("--no-open", action="store_true", help="don't open the browser")
    args = parser.parse_args()
    if args.setup:
        return setup()
    url = f"http://localhost:{args.port}"
    try:
        httpd = Server(args.port)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        if not already_running(url):
            sys.exit(f"Port {args.port} is used by another app. Try: ani-gui --port 8500")
        print(f"Already running at {url}")
        return open_browser(url)
    print(f"ani-gui is running at {url}\nPress Ctrl+C to stop.")
    if not args.no_open:
        open_browser(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    httpd.server_close()
    if httpd.restart:
        os.execv(sys.executable, [sys.executable, sys.argv[0], "--no-open",
                                  "--port", str(args.port)])


if __name__ == "__main__":
    main()
