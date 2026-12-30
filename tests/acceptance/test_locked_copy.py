"""A friend's self-updating copy in the app: locked or switched off, it shows only "Git error 128".

The copy is made managed for real (a key and the folder record in a temporary state folder), so the
app's own PROJECT_ROOT, lock file and checks are used; only GitHub's answer is simulated.
"""

import subprocess
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from rangescan import download, selfupdate
from rangescan.settings import PROJECT_ROOT

APP = str(Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py")
REFUSED = subprocess.CompletedProcess([], 128, "", "git@github.com: Permission denied (publickey).")


@pytest.fixture()
def managed_copy(monkeypatch, tmp_path):
    monkeypatch.setenv("RANGESCAN_STATE_DIR", str(tmp_path / "state"))
    selfupdate.key_path().parent.mkdir(parents=True)
    selfupdate.key_path().write_text("private key")
    selfupdate._managed_record().write_text(str(PROJECT_ROOT.resolve()))
    monkeypatch.setattr(download, "_job", None)
    monkeypatch.setattr(download, "start", lambda *a, **k: pytest.fail("no download may start"))
    assert selfupdate.managed(PROJECT_ROOT)


def test_a_locked_copy_shows_only_the_error(managed_copy):
    selfupdate._lock("test")
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception
    assert [e.value for e in at.error] == ["Git error 128"]
    assert not at.title and not at.tabs and not at.button


def test_update_prices_with_a_refused_key_locks_the_app(managed_copy, monkeypatch):
    real = selfupdate._git
    monkeypatch.setattr(selfupdate, "_git", lambda root, *args, **kw: REFUSED if args[0] == "ls-remote"
                        else real(root, *args, **kw))
    at = AppTest.from_file(APP, default_timeout=180).run()
    assert not at.exception and len(at.tabs) == 3 and not selfupdate.is_locked()
    at.button(key="update_prices").click().run()
    assert not at.exception and selfupdate.is_locked()
    assert [e.value for e in at.error] == ["Git error 128"] and not at.tabs


def test_the_owner_s_copy_is_never_locked(monkeypatch, tmp_path):
    monkeypatch.setenv("RANGESCAN_STATE_DIR", str(tmp_path / "no state"))
    assert not selfupdate.managed(PROJECT_ROOT) and not selfupdate.locked_for_app(PROJECT_ROOT)
    at = AppTest.from_file(APP, default_timeout=180).run()
    assert not at.exception and len(at.tabs) == 3 and not at.error
