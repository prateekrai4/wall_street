#!/usr/bin/env bash
# Publishes the app to your friend repository's `stable` branch, which their copy updates from
# every time it starts (see Connect-Windows.ps1).
#
#   tools/release.sh <friend repository>               release the current main branch
#   tools/release.sh <friend repository> --switch-off  release it with a SWITCHED_OFF file: their
#                                                       app shows only "Git error 128"
#   tools/release.sh <friend repository> --switch-on   release it without that file again
#
# <friend repository> is like git@github.com:you/asx-range-scanner-app.git (an empty private
# repository the first time). Each release is one new commit holding main's files only - no
# history and no prices, which Git does not track - on top of the previous release. Only this
# script's git fetch and git push talk to that repository; your branches and files are unchanged
# (a temporary index is used and removed).
set -euo pipefail

usage="Usage: tools/release.sh <friend repository> [--switch-off|--switch-on]"
repo="${1:?$usage}"
mode="${2:-release}"
case "$mode" in release|--switch-off|--switch-on) ;; *) echo "$usage" >&2; exit 2 ;; esac

root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
cd "$root"
refuse() { echo "Nothing was released: $1" >&2; exit 1; }

# A release is main as committed: nothing uncommitted, and nothing .gitignore keeps out (prices,
# results, caches), so the one list of what must never be shared is .gitignore
[ "$(git rev-parse --abbrev-ref HEAD)" = "main" ] || refuse "switch to the main branch first."
git diff --quiet HEAD -- || refuse "commit (or undo) your changes first; a release is main as committed."
ignored="$(git ls-tree -r --name-only main | git check-ignore --no-index --stdin || true)"
[ -z "$ignored" ] || refuse "main tracks files .gitignore leaves out, such as $(echo "$ignored" | head -1)."
# Without these the friend's copy could never update again
git cat-file -e main:rangescan/selfupdate.py 2>/dev/null || refuse "main has no rangescan/selfupdate.py."
git show main:windows/start.ps1 2>/dev/null | grep -q "rangescan.selfupdate start" \
    || refuse "main's windows/start.ps1 does not run the update check."

# The previous release, if there is one
if ! heads="$(git ls-remote "$repo" refs/heads/stable)"; then
    echo "Could not reach $repo." >&2
    exit 1
fi
parent=""
if [ -n "$heads" ]; then
    git fetch --quiet "$repo" stable
    parent="$(git rev-parse FETCH_HEAD)"
fi

# main's files in a temporary index, with or without SWITCHED_OFF
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
export GIT_INDEX_FILE="$scratch/index"
git read-tree main
if [ "$mode" = "--switch-off" ]; then
    blob="$(printf 'Switched off by the owner. Release without this file to switch the app back on.\n' \
        | git hash-object -w --stdin)"
    git update-index --add --cacheinfo "100644,$blob,SWITCHED_OFF"
else
    git rm --cached --quiet --ignore-unmatch SWITCHED_OFF
fi
tree="$(git write-tree)"

if [ -n "$parent" ] && [ "$(git rev-parse "$parent^{tree}")" = "$tree" ]; then
    echo "Nothing to release: $repo already has these files."
    exit 0
fi
message="Release $(git rev-parse --short main)"
[ "$mode" = "--switch-off" ] && message="$message (switched off)"
if [ -n "$parent" ]; then
    commit="$(git commit-tree "$tree" -p "$parent" -m "$message")"
else
    commit="$(git commit-tree "$tree" -m "$message")"
fi
git push --quiet "$repo" "$commit:refs/heads/stable"
echo "Released $(git rev-parse --short "$commit") to $repo (stable): $message"
