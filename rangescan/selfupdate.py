"""Keeping a friend's copy of the app up to date from a private GitHub repository, and locking it.

A *managed* copy is the one app folder that `connect` set up: a Git working copy of the friend
repository's `stable` branch, with a read-only access key (a GitHub deploy key) that was made on
that PC and is kept in the user's app-data folder, never in the app folder. On every start
(`python -m rangescan.selfupdate start`, run by windows/start.ps1):

- GitHub accepts the key: the copy moves to the latest `stable` release, reinstalling the
  libraries when requirements.txt changed and going back to the previous release if that fails
- GitHub cannot be reached: the current version opens
- GitHub refuses the key (deploy key removed, or the repository gone): the app shows only
  "Git error 128" and remembers it, so it stays locked even offline until a check succeeds again
- the release holds a SWITCHED_OFF file: the same error, while every start still checks for
  updates, so a later release without the file switches the app back on
- a fault on the PC itself (an unreadable key, a Git safety refusal): the current version opens
  and nothing is locked

Any other folder (the owner's working copy, a plain zip install) is never touched.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

BRANCH = "stable"
SWITCH_OFF = "SWITCHED_OFF"
LOCKED_MESSAGE = "Git error 128"
RUN, LOCKED = 0, 10                  # exit codes of `start`
APP_FOLDER = "ASXRangeScanner"      # no spaces: the key path goes through ssh-keygen, ssh and a shell
OLD_APP_FOLDER = "ASX Range Scanner"  # where versions before the rename kept it
STALE_SECONDS = 600                  # a Git or update lock older than this was left by a crash
# GitHub's published SSH host keys (https://api.github.com/meta), so a connection is never made to
# anything pretending to be GitHub, and nothing is ever accepted on first sight
GITHUB_HOST_KEYS = [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl",
    "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBEmKSENjQEezOmxkZMy7opKgwFB9nkt5YRrYMjN"
    "uG5N87uRgg6CLrbo5wAdT/y6v0mKV0U2w0WZ2YB/++Tpockg=",
    "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQCj7ndNxQowgcQnjshcLrqPEiiphnt+VTTvDP6mHBL9j1aNUkY4Ue1gvwnGLVlOhGeYrnZaMgRK6"
    "+PKCUXaDbC7qtbW8gIkhL7aGCsOr/C56SJMy/BCZfxd1nWzAOxSDPgVsmerOBYfNqltV9/hWCqBywINIR+5dIg6JTJ72pcEpEjcYgXkE2YEFXV1JH"
    "nsKgbLWNlhScqb2UmyRkQyytRLtL+38TGxkxCflmO+5Z8CSSNY7GidjMIZ7Q4zMjA2n1nGrlTDkzwDCsw+wqFPGQA179cnfGWOWRVruj16z6Xyvxvj"
    "Jwbz0wQZ75XK5tKSb7FNyeIEs4TT4jk+S4dhPeAUC5y+bDYirYgM4GC7uEnztnZyaVWQ7B381AK4Qdrwt51ZqExKbQpTUNn+EjqoTwvqNj4kqx5QUC"
    "I0ThS/YkOxJCXmPUWZbhjpCg56i+2aB6CmK2JGhn57K5mj0MNdBXA4/WnwH6XoPWJzK5Nyu2zB3nAZp+S5hpQs+p1vN1/wsjk=",
]
# Faults on this PC, checked first: ssh then still reaches GitHub without a key, which would
# otherwise look like a refusal and lock the app for nothing
LOCAL_SIGNS = ("load key", "bad permissions", "unprotected private key", "not accessible", "no such identity",
               "invalid format", "dubious ownership", "could not run git")
# What GitHub says when it turns the key away, as opposed to the network failing
REFUSED_SIGNS = ("permission denied (publickey)", "repository not found", "access denied")


def state_dir() -> Path:
    """Where the key and the lock live: the user's app-data folder, outside the app folder."""
    if os.environ.get("RANGESCAN_STATE_DIR"):
        return Path(os.environ["RANGESCAN_STATE_DIR"])
    if os.name == "nt":
        return _moved_from_old_name(Path(os.environ.get("LOCALAPPDATA", str(Path.home()))))
    return Path.home() / ".local" / "state" / "asx-range-scanner"


def _moved_from_old_name(base: Path) -> Path:
    """The state folder under `base`, first moving one an earlier version made as "ASX Range Scanner"."""
    folder, old = base / APP_FOLDER, base / OLD_APP_FOLDER
    if old.is_dir() and not folder.exists():
        try:
            old.rename(folder)
        except OSError:
            return old
    return folder


def key_path() -> Path:
    return state_dir() / "access" / "key"


def known_hosts_path() -> Path:
    return state_dir() / "access" / "known_hosts"


def lock_path() -> Path:
    return state_dir() / "locked.json"


def _managed_record() -> Path:
    return state_dir() / "managed_folder.txt"


def _install_pending() -> Path:
    return state_dir() / "install_pending"


def _same_folder(a: Path, b: Path) -> bool:
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))


def managed(root: Path) -> bool:
    """Only the folder `connect` set up, with its key, is ever updated or locked."""
    record = _managed_record()
    return (key_path().exists() and (Path(root) / ".git").exists() and record.exists()
            and _same_folder(Path(record.read_text().strip()), Path(root)))


def is_locked() -> bool:
    return lock_path().exists()


def _lock(detail: str) -> None:
    lock_path().parent.mkdir(parents=True, exist_ok=True)
    lock_path().write_text(json.dumps({"since": datetime.now(timezone.utc).isoformat(), "detail": detail}))


def _unlock() -> None:
    lock_path().unlink(missing_ok=True)


def switched_off(root: Path) -> bool:
    """Whether the current release holds SWITCHED_OFF (read from Git, so deleting the file does not help)."""
    return _git(Path(root), "cat-file", "-e", f"HEAD:{SWITCH_OFF}", timeout=30).returncode == 0


def locked_for_app(root: Path) -> bool:
    """True when a managed copy must show only the error: access refused, or switched off by a release."""
    return managed(root) and (is_locked() or switched_off(root))


def git_executable(root: Path) -> str:
    """The portable Git the Windows setup downloads, or Git on the PATH."""
    portable = Path(root) / "windows" / "tools" / "git" / "cmd" / "git.exe"
    return str(portable) if portable.exists() else (shutil.which("git") or "git")


def ssh_command() -> str:
    """The ssh Git runs: Windows' own OpenSSH where it exists, with only the key and GitHub's pinned host keys.

    `-F none` ignores any personal ssh configuration. Paths use forward slashes, which Windows
    accepts, because Git hands this line to a shell.
    """
    windows_ssh = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh.exe"
    ssh = windows_ssh.as_posix() if os.name == "nt" and windows_ssh.exists() else "ssh"
    return (f'"{ssh}" -F none -i "{key_path().as_posix()}" -o IdentitiesOnly=yes -o BatchMode=yes '
            f'-o StrictHostKeyChecking=yes -o UserKnownHostsFile="{known_hosts_path().as_posix()}" '
            f"-o ConnectTimeout=15")


def _write_known_hosts() -> None:
    """GitHub's pinned host keys, rewritten each time so a key this code knows is always in place."""
    known_hosts_path().parent.mkdir(parents=True, exist_ok=True)
    known_hosts_path().write_text("".join(f"github.com {k}\n" for k in GITHUB_HOST_KEYS), newline="\n")


def _git(root: Path, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": ssh_command()}
    # safe.directory: a folder made from an administrator window, or on a USB drive, is owned by
    # someone else as far as Git is concerned; this one folder is trusted for these commands only
    command = [git_executable(root), "-c", f"safe.directory={Path(root).resolve().as_posix()}", *args]
    try:
        return subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "timed out")
    except OSError as err:
        return subprocess.CompletedProcess(args, 127, "", f"could not run git: {err}")


def classify(proc: subprocess.CompletedProcess) -> str:
    """ok; local (a fault on this PC, never a lock); refused (GitHub turned the key away); offline (anything else)."""
    if proc.returncode == 0:
        return "ok"
    text = (proc.stderr or "").lower()
    if any(sign in text for sign in LOCAL_SIGNS):
        return "local"
    return "refused" if any(sign in text for sign in REFUSED_SIGNS) else "offline"


def _rev(root: Path, ref: str) -> str:
    return _git(root, "rev-parse", ref).stdout.strip()


def _clear_stale(path: Path) -> None:
    """Remove a lock file left behind by a crash or a closed window."""
    try:
        if path.exists() and time.time() - path.stat().st_mtime > STALE_SECONDS:
            path.unlink()
    except OSError:
        pass


def install_libraries(root: Path) -> bool:
    """Install requirements.txt into the running Python with uv (from the Windows setup) or pip."""
    requirements = str(Path(root) / "requirements.txt")
    uv = Path(root) / "windows" / "tools" / "uv.exe"
    uv = str(uv) if uv.exists() else shutil.which("uv")
    command = ([uv, "pip", "install", "--link-mode", "copy", "--python", sys.executable, "-r", requirements] if uv
               else [sys.executable, "-m", "pip", "install", "-r", requirements])
    try:
        return subprocess.run(command, cwd=root).returncode == 0
    except OSError:
        return False


def update(root: Path, install: Callable[[Path], bool] = install_libraries) -> str:
    """Bring a managed copy up to date: updated, current, offline, refused, busy or failed (current version kept)."""
    root = Path(root)
    busy = state_dir() / "updating"
    _clear_stale(busy)
    try:
        busy.parent.mkdir(parents=True, exist_ok=True)
        busy.touch(exist_ok=False)                     # one update at a time (the shortcut clicked twice)
    except FileExistsError:
        return "busy"
    try:
        return _update(root, install)
    finally:
        busy.unlink(missing_ok=True)


def _update(root: Path, install: Callable[[Path], bool]) -> str:
    _write_known_hosts()
    _clear_stale(root / ".git" / "index.lock")
    state = classify(_git(root, "fetch", "--quiet", "origin", BRANCH))
    if state == "refused":
        _lock("GitHub refused the access key")
        return "refused"
    if state == "local":
        return "failed"
    if state != "ok":
        return "offline"
    _unlock()
    if _install_pending().exists() and install(root):   # left over from connect
        _install_pending().unlink(missing_ok=True)
    old, new = _rev(root, "HEAD"), _rev(root, f"origin/{BRANCH}")
    if not new or old == new:
        return "current"
    if _git(root, "merge", "--ff-only", "--quiet", f"origin/{BRANCH}").returncode != 0:
        # The release history was rewritten: take the release as it is (only tracked code changes;
        # the downloaded prices and results are ignored by Git and stay)
        if _git(root, "reset", "--hard", "--quiet", f"origin/{BRANCH}").returncode != 0:
            return "failed"
    changed = _git(root, "diff", "--name-only", old, "HEAD", "--", "requirements.txt").stdout.strip()
    if changed and not install(root):
        _git(root, "reset", "--hard", "--quiet", old)
        install(root)
        return "failed"
    return "updated"


def start(root: Path, install: Callable[[Path], bool] = install_libraries) -> int:
    """Check for an update; RUN to open the app, or LOCKED to show only the error."""
    root = Path(root)
    if not managed(root):
        record = _managed_record()
        if key_path().exists() and record.exists():
            print(f"Updates are set up for another folder ({record.read_text().strip()}). "
                  "Run Connect-Windows.ps1 in this folder to update this one.")
        else:
            print("Updates are not set up for this copy (Connect-Windows.ps1 sets them up).")
        return RUN
    print("Checking for updates...")
    result = update(root, install)
    messages = {
        "updated": "Updated to the latest version.",
        "current": "Up to date.",
        "offline": "Could not reach GitHub; opening the current version.",
        "busy": "Another start is already updating; opening the current version.",
        "failed": "An update could not be installed; opening the current version.",
    }
    if result in messages:
        print(messages[result])
    return LOCKED if is_locked() or switched_off(root) else RUN


def check_access(root: Path) -> str:
    """A quick check of the key (used when prices are downloaded): ok, refused (now locked), local or offline."""
    _write_known_hosts()
    state = classify(_git(Path(root), "ls-remote", "--quiet", "origin", f"refs/heads/{BRANCH}", timeout=30))
    if state == "refused":
        _lock("GitHub refused the access key")
    elif state == "ok":
        _unlock()
    return state


def repository_url(text: str) -> tuple[str, str | None]:
    """The SSH URL for what was pasted (owner/name, a github.com link or an SSH URL), and owner/name.

    Only GitHub repositories are accepted, so a start never opens a login window; an existing local
    folder is also accepted (for tests). Anything else raises ValueError.
    """
    text = text.strip()
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)?"
                         r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?", text)
    if match and not Path(text).exists():
        name = f"{match.group(1)}/{match.group(2)}"
        return f"git@github.com:{name}.git", name
    if text and Path(text).exists():
        return text, None
    raise ValueError(f"'{text}' is not a GitHub repository; paste it like yourname/asx-range-scanner-app")


def _make_key() -> None:
    """A new ed25519 key with no passphrase (the app must start unattended), readable by this user only."""
    windows_tools = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    keygen = windows_tools / "OpenSSH" / "ssh-keygen.exe"
    keygen = str(keygen) if os.name == "nt" and keygen.exists() else "ssh-keygen"
    try:
        made = subprocess.run([keygen, "-q", "-t", "ed25519", "-N", "", "-C", f"asx-range-scanner {platform.node()}",
                               "-f", str(key_path())], capture_output=True, text=True)
    except OSError as err:
        raise RuntimeError(f"could not run ssh-keygen ({err})") from err
    if made.returncode != 0 or not key_path().exists():
        raise RuntimeError((made.stderr or made.stdout or "ssh-keygen gave no reason").strip())
    if os.name == "nt":   # Windows' ssh refuses a key other accounts can read
        subprocess.run([str(windows_tools / "icacls.exe"), str(key_path()), "/inheritance:r", "/grant:r",
                        f"{os.environ.get('USERNAME', '')}:F"], capture_output=True)


def _copy_to_clipboard(text: str) -> bool:
    command = ["clip"] if os.name == "nt" else (["pbcopy"] if shutil.which("pbcopy") else None)
    if command is None:
        return False
    try:
        return subprocess.run(command, input=text, text=True).returncode == 0
    except OSError:
        return False


def _sandboxed_python() -> str | None:
    """The Microsoft Store's Python hides app-data files from other programs, so ssh could never find the key."""
    if any(mark in sys.base_prefix for mark in ("WindowsApps", "PythonSoftwareFoundation")):
        return ("This copy runs on the Microsoft Store's Python, which hides the access key from ssh. "
                "Run Setup-Windows.ps1 again (it rebuilds the environment with uv's own Python), then this again.")
    return None


def _connect_blocker(root: Path, url: str) -> str | None:
    """Why this folder must not be connected: it belongs to another repository, or has unsaved changes."""
    if not (root / ".git").exists():
        return None
    origin = _git(root, "remote", "get-url", "origin")
    if origin.returncode == 0 and origin.stdout.strip() != url:
        return f"This folder is already a copy of {origin.stdout.strip()}; connect a fresh copy of the app instead."
    if _git(root, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        return "This folder has changed files Git would overwrite; connect a fresh copy of the app instead."
    return None


def connect(root: Path, repository: str, make_key: Callable[[], None] = _make_key,
            ask: Callable[[str], str] = input, open_page: Callable[[str], object] = webbrowser.open,
            install: Callable[[Path], bool] = install_libraries) -> int:
    """Make this copy update itself from `repository`; 0 when connected, 1 when stopped."""
    root = Path(root)
    try:
        url, name = repository_url(repository)
    except ValueError as err:
        print(err)
        return 1
    blocker = _connect_blocker(root, url) or _sandboxed_python()
    if blocker:
        print(blocker)
        return 1
    _write_known_hosts()
    if not key_path().exists():
        try:
            make_key()
        except (RuntimeError, subprocess.CalledProcessError) as err:
            print(f"Could not make the access key in {key_path().parent}: {err}")
            return 1
    public = Path(str(key_path()) + ".pub").read_text().strip()

    page = f"https://github.com/{name}/settings/keys/new" if name else None
    print("\nThis PC's access key (the public half, safe to share):\n")
    print(public + "\n")
    copied = _copy_to_clipboard(public)
    print("1. On GitHub, open " + (page or f"the deploy keys settings of {url}")
          + (" (opening it in the browser now)." if page else "."))
    print("2. Title: a name for this PC. Key: " + ("paste (it is already copied)." if copied else "paste the line above."))
    print("3. Leave 'Allow write access' unticked, then click 'Add key'.")
    print("Keep a copy of the key line above: adding it again later restores access.")
    if page:
        open_page(page)

    while True:
        answer = ask("\nPress Enter once the key is added on GitHub (or type q and Enter to stop): ")
        if answer.strip().lower() == "q":
            print("Stopped. Nothing was changed in the app folder.")
            return 1
        probe = _git(root, "ls-remote", url, f"refs/heads/{BRANCH}", timeout=60)
        state = classify(probe)
        if state == "ok" and probe.stdout.strip():
            break
        if state == "ok":
            print(f"That repository has no '{BRANCH}' release yet. Run tools/release.sh on your Mac first, "
                  "then press Enter here again.")
        elif state == "refused":
            print("GitHub does not accept the key yet. Check it was added to this repository, then try again.")
        else:
            print("Could not reach GitHub: " + ((probe.stderr or "").strip().splitlines() or ["no detail"])[-1])

    if not (root / ".git").exists():
        _git(root, "init", "--quiet")
    if _git(root, "remote", "get-url", "origin").returncode == 0:
        _git(root, "remote", "set-url", "origin", url)
    else:
        _git(root, "remote", "add", "origin", url)
    steps = [("fetch", "--quiet", "origin", BRANCH), ("checkout", "--quiet", "-f", "-B", BRANCH, f"origin/{BRANCH}")]
    for step in steps:
        done = _git(root, *step)
        if done.returncode != 0:
            print("Could not set up the updates: " + (done.stderr or "").strip())
            return 1
    _managed_record().write_text(str(root.resolve()))
    _unlock()
    print(f"\nConnected. Every time the app starts it now updates from {url} ({BRANCH}).")
    if not install(root):
        _install_pending().touch()
        print("The app's libraries could not be brought up to date now; the next start tries again.")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = Path(__file__).resolve().parents[1]
    if argv[:1] == ["start"]:
        return start(root)
    if argv[:1] == ["check"]:
        print(check_access(root))
        return 0
    if argv[:1] == ["connect"] and len(argv) == 2:
        return connect(root, argv[1])
    print("Usage: python -m rangescan.selfupdate start | check | connect <owner/repository>")
    return 2


if __name__ == "__main__":
    sys.exit(main())
