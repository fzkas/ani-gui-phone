#!/bin/sh
# Publishes an update that installed copies will offer:  ./release.sh 1.2.0 "What changed."
set -e
cd "$(dirname "$0")"
version=$1 notes=$2
[ -n "$notes" ] || { echo 'usage: ./release.sh VERSION "What changed."'; exit 1; }
echo "$version" | grep -Eqx '[0-9]+\.[0-9]+\.[0-9]+' || { echo "The version must look like 1.2.0"; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "Commit your changes first."; exit 1; }
repo=$(sed -n 's/^REPO = "\([^"]*\)".*/\1/p' src/version.py)

sed -i "s/^VERSION = .*/VERSION = \"$version\"/" src/version.py
./build.sh
python3 - "$version" "$notes" > dist/update.json <<'PY'
import hashlib, json, pathlib, sys
data = pathlib.Path("dist/ani-gui.pyz").read_bytes()
print(json.dumps({"version": sys.argv[1], "notes": sys.argv[2],
                  "sha256": hashlib.sha256(data).hexdigest()}))
PY
git diff --quiet || git commit -qam "Release $version"
git push
gh release create "v$version" dist/ani-gui.pyz dist/update.json \
    --repo "$repo" --target "$(git rev-parse HEAD)" --title "$version" --notes "$notes"
