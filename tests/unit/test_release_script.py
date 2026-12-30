"""tools/release.sh: each release is one commit of main's files (no history, no ignored files) on the friend's stable,
and it refuses a release that is not main as committed, carries ignored files, or would strand the friend's copy."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(shutil.which("git") is None or shutil.which("bash") is None,
                                reason="needs git and bash")


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture()
def setup(tmp_path, monkeypatch):
    """A small owner repository on main (this project's .gitignore and release.sh) and an empty friend repository."""
    for name, value in (("GIT_AUTHOR_NAME", "Owner"), ("GIT_AUTHOR_EMAIL", "owner@example.com"),
                        ("GIT_COMMITTER_NAME", "Owner"), ("GIT_COMMITTER_EMAIL", "owner@example.com")):
        monkeypatch.setenv(name, value)
    owner = tmp_path / "owner"
    for folder in ("tools", "rangescan", "windows", "app"):
        (owner / folder).mkdir(parents=True)
    shutil.copy(ROOT / ".gitignore", owner / ".gitignore")
    shutil.copy(ROOT / "tools" / "release.sh", owner / "tools" / "release.sh")
    (owner / "rangescan" / "selfupdate.py").write_text("# updater\n")
    (owner / "windows" / "start.ps1").write_text("& $Python -m rangescan.selfupdate start\n")
    (owner / "app" / "streamlit_app.py").write_text("print('app')\n")
    _git(owner, "init", "--quiet", "-b", "main")
    _git(owner, "add", "-A")
    _git(owner, "commit", "--quiet", "-m", "first")
    _git(owner, "commit", "--quiet", "--allow-empty", "-m", "history the friend must not get")
    friend = tmp_path / "friend.git"
    _git(tmp_path, "init", "--quiet", "--bare", str(friend))
    return owner, friend


def _release(owner, friend, *mode):
    return subprocess.run(["bash", str(owner / "tools" / "release.sh"), str(friend), *mode], cwd=owner,
                          capture_output=True, text=True, env=os.environ)


def test_releases_carry_main_s_files_only_and_switch_off_and_on(setup):
    owner, friend = setup
    first = _release(owner, friend)
    assert first.returncode == 0, first.stderr
    assert _git(friend, "rev-list", "--count", "stable") == "1"                       # no history from main
    assert _git(friend, "rev-parse", "stable^{tree}") == _git(owner, "rev-parse", "main^{tree}")

    again = _release(owner, friend)
    assert again.returncode == 0 and "Nothing to release" in again.stdout
    assert _git(friend, "rev-list", "--count", "stable") == "1"

    assert _release(owner, friend, "--switch-off").returncode == 0
    assert "SWITCHED_OFF" in _git(friend, "ls-tree", "--name-only", "stable").splitlines()
    assert _release(owner, friend, "--switch-on").returncode == 0
    assert "SWITCHED_OFF" not in _git(friend, "ls-tree", "--name-only", "stable").splitlines()
    assert _git(friend, "rev-list", "--count", "stable") == "3"                       # each on top of the last
    assert _git(friend, "rev-parse", "stable^{tree}") == _git(owner, "rev-parse", "main^{tree}")
    assert _git(owner, "status", "--porcelain") == "" and _git(owner, "rev-parse", "--abbrev-ref", "HEAD") == "main"


def _refused(owner, friend, reason):
    result = _release(owner, friend)
    assert result.returncode == 1 and "Nothing was released" in result.stderr and reason in result.stderr, result
    assert _git(friend, "for-each-ref") == ""                                         # nothing reached the friend


def test_only_main_as_committed_is_released(setup):
    owner, friend = setup
    (owner / "app" / "streamlit_app.py").write_text("print('not committed')\n")
    _refused(owner, friend, "commit")
    _git(owner, "checkout", "--quiet", "--", ".")
    _git(owner, "checkout", "--quiet", "-b", "experiment")
    _refused(owner, friend, "main branch")


def test_files_gitignore_leaves_out_are_never_released_even_in_a_long_listing(setup):
    owner, friend = setup
    bulk = owner / "bulk"
    bulk.mkdir()
    for i in range(4000):                                                             # a listing well over 64 KB
        (bulk / f"file_{i:05d}.txt").write_text("x")
    (owner / "results").mkdir()
    (owner / "results" / "zz_scores.csv").write_text("derived from prices\n")         # listed after the bulk
    _git(owner, "add", "-A")
    _git(owner, "add", "-f", "results/zz_scores.csv")
    _git(owner, "commit", "--quiet", "-m", "oops")
    _refused(owner, friend, "results/zz_scores.csv")


def test_a_release_that_would_strand_the_friend_s_copy_is_refused(setup):
    owner, friend = setup
    (owner / "windows" / "start.ps1").write_text("& $Python -m streamlit run app\n")
    _git(owner, "commit", "--quiet", "-am", "lost the update check")
    _refused(owner, friend, "update check")
    _git(owner, "rm", "--quiet", "rangescan/selfupdate.py")
    _git(owner, "commit", "--quiet", "-m", "lost the updater")
    _refused(owner, friend, "selfupdate.py")


def test_a_bad_mode_or_an_unreachable_repository_releases_nothing(setup, tmp_path):
    owner, friend = setup
    assert _release(owner, friend, "--everything").returncode == 2
    missing = _release(owner, tmp_path / "nowhere.git")
    assert missing.returncode == 1 and "Could not reach" in missing.stderr
