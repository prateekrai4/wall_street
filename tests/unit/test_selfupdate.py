"""The self-updating friend copy: updates, roll-back, switch-off, the remembered lock and connect.

Real Git against throwaway local repositories stands in for GitHub; only GitHub's refusal of a key
is simulated, by its error text.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from rangescan import selfupdate

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
REFUSED = subprocess.CompletedProcess([], 128, "", "ERROR: Repository not found.\nfatal: Could not read from remote "
                                                  "repository.\n")


def _run(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """Its own state folder and Git identity, so nothing touches the real ones."""
    monkeypatch.setenv("RANGESCAN_STATE_DIR", str(tmp_path / "state"))
    for name, value in (("GIT_AUTHOR_NAME", "Owner"), ("GIT_AUTHOR_EMAIL", "owner@example.com"),
                        ("GIT_COMMITTER_NAME", "Owner"), ("GIT_COMMITTER_EMAIL", "owner@example.com")):
        monkeypatch.setenv(name, value)


class Repos:
    """A bare repository playing the friend repository, the owner's working copy, and the friend's copy."""

    def __init__(self, tmp: Path):
        self.remote, self.dev, self.app = tmp / "remote.git", tmp / "dev", tmp / "app"
        _run(tmp, "init", "--quiet", "--bare", str(self.remote))
        _run(tmp, "init", "--quiet", str(self.dev))
        self.write({".gitignore": "data/\n", "requirements.txt": "pandas==1\n", "app.py": "v1\n"})
        self.release("first")

    def write(self, files: dict):
        for name, text in files.items():
            (self.dev / name).write_text(text)

    def release(self, message: str, remove=()):
        for name in remove:
            _run(self.dev, "rm", "--quiet", name)
        _run(self.dev, "add", "-A")
        _run(self.dev, "commit", "--quiet", "-m", message)
        _run(self.dev, "push", "--quiet", "--force", str(self.remote), "HEAD:refs/heads/stable")

    def clone(self):
        _run(self.app.parent, "clone", "--quiet", "-b", "stable", str(self.remote), str(self.app))
        (self.app / "data").mkdir()
        (self.app / "data" / "prices.csv").write_text("downloaded\n")      # ignored, must survive
        selfupdate.key_path().parent.mkdir(parents=True, exist_ok=True)
        selfupdate.key_path().write_text("private key")                     # with the record, makes it managed
        selfupdate._managed_record().write_text(str(self.app.resolve()))
        return self.app

    def head(self, where):
        return _run(where, "rev-parse", "HEAD" if where != self.remote else "stable")


@pytest.fixture()
def repos(tmp_path):
    return Repos(tmp_path)


class Installs:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, 0

    def __call__(self, root):
        self.calls += 1
        return self.ok


# --- recognising GitHub's answers -------------------------------------------------------------------------

@pytest.mark.parametrize("stderr, state", [
    ("git@github.com: Permission denied (publickey).\nfatal: Could not read from remote repository.", "refused"),
    ("ERROR: Repository not found.\nfatal: Could not read from remote repository.", "refused"),
    ("ERROR: Access denied: repository disabled.", "refused"),
    ("ssh: Could not resolve hostname github.com: No such host is known.\nfatal: Could not read from remote "
     "repository.", "offline"),
    ("ssh: connect to host github.com port 22: Connection timed out", "offline"),
    ("Host key verification failed.\nfatal: Could not read from remote repository.", "offline"),
    ("timed out", "offline"),
    ('Load key "C:/Users/a/AppData/Local/ASX Range Scanner/access/key": bad permissions\n'
     "git@github.com: Permission denied (publickey).", "local"),
    ("Warning: Identity file C:/x/key not accessible: No such file or directory.\n"
     "git@github.com: Permission denied (publickey).", "local"),
    ("fatal: detected dubious ownership in repository at 'D:/ASX'", "local"),
])
def test_a_refusal_is_told_apart_from_no_network(stderr, state):
    assert selfupdate.classify(subprocess.CompletedProcess([], 128, "", stderr)) == state
    assert selfupdate.classify(subprocess.CompletedProcess([], 0, "abc\trefs/heads/stable", "")) == "ok"


@pytest.mark.parametrize("pasted, url, name", [
    ("you/asx-app", "git@github.com:you/asx-app.git", "you/asx-app"),
    ("https://github.com/you/asx-app", "git@github.com:you/asx-app.git", "you/asx-app"),
    ("https://github.com/you/asx-app.git", "git@github.com:you/asx-app.git", "you/asx-app"),
    (" git@github.com:you/asx-app.git \n", "git@github.com:you/asx-app.git", "you/asx-app"),
])
def test_whatever_form_of_the_repository_is_pasted(pasted, url, name):
    assert selfupdate.repository_url(pasted) == (url, name)


def test_only_github_repositories_or_an_existing_folder_are_accepted(tmp_path):
    assert selfupdate.repository_url(str(tmp_path)) == (str(tmp_path), None)
    for junk in ("", "https://gitlab.com/you/app", "not a repo", "ftp://x/y/z"):
        with pytest.raises(ValueError):
            selfupdate.repository_url(junk)


def test_ssh_uses_the_key_and_github_s_pinned_host_keys_only():
    command = selfupdate.ssh_command()
    assert f'-i "{selfupdate.key_path().as_posix()}"' in command
    assert "StrictHostKeyChecking=yes" in command and "BatchMode=yes" in command and "IdentitiesOnly=yes" in command
    assert "accept-new" not in command and "\\" not in command
    assert len(selfupdate.GITHUB_HOST_KEYS) == 3 and all(" " in k for k in selfupdate.GITHUB_HOST_KEYS)


# --- starts -----------------------------------------------------------------------------------------------

def test_a_copy_without_the_key_is_never_touched(monkeypatch, repos):
    repos.clone()
    selfupdate.key_path().unlink()
    monkeypatch.setattr(selfupdate, "_git", lambda *a, **k: pytest.fail("git must not run"))
    assert selfupdate.start(repos.app) == selfupdate.RUN and not selfupdate.locked_for_app(repos.app)


def test_each_start_moves_to_the_latest_release(repos):
    app, installs = repos.clone(), Installs()
    assert selfupdate.start(app, installs) == selfupdate.RUN and installs.calls == 0   # nothing new
    repos.write({"app.py": "v2\n"})
    repos.release("second")
    assert selfupdate.update(app, installs) == "updated"
    assert repos.head(app) == repos.head(repos.remote) and (app / "app.py").read_text() == "v2\n"
    assert installs.calls == 0                                          # libraries unchanged
    assert (app / "data" / "prices.csv").read_text() == "downloaded\n"


def test_new_libraries_are_installed_and_a_failed_install_keeps_the_previous_release(repos):
    app = repos.clone()
    repos.write({"requirements.txt": "pandas==2\n", "app.py": "v2\n"})
    repos.release("new libraries")
    good = Installs()
    assert selfupdate.update(app, good) == "updated" and good.calls == 1
    previous = repos.head(app)
    repos.write({"requirements.txt": "pandas==3\n", "app.py": "v3\n"})
    repos.release("broken libraries")
    bad = Installs(ok=False)
    assert selfupdate.update(app, bad) == "failed"
    assert repos.head(app) == previous and (app / "app.py").read_text() == "v2\n"
    assert bad.calls == 2                                               # the new set, then the old one again
    assert selfupdate.start(app, Installs(ok=False)) == selfupdate.RUN  # the current version still opens


def test_a_switch_off_release_locks_and_a_later_release_switches_back_on(repos):
    app = repos.clone()
    repos.write({"SWITCHED_OFF": "off\n"})
    repos.release("switched off")
    assert selfupdate.start(app, Installs()) == selfupdate.LOCKED and selfupdate.locked_for_app(app)
    _run(app, "remote", "set-url", "origin", str(repos.remote) + ".gone")
    assert selfupdate.start(app, Installs()) == selfupdate.LOCKED        # still off with no connection
    _run(app, "remote", "set-url", "origin", str(repos.remote))
    repos.release("switched on", remove=["SWITCHED_OFF"])
    assert selfupdate.start(app, Installs()) == selfupdate.RUN and not selfupdate.locked_for_app(app)


def test_a_refused_key_locks_even_offline_until_github_accepts_it_again(monkeypatch, repos):
    app = repos.clone()
    real = selfupdate._git
    monkeypatch.setattr(selfupdate, "_git", lambda root, *args, **kw: REFUSED if args[0] == "fetch"
                        else real(root, *args, **kw))
    assert selfupdate.start(app, Installs()) == selfupdate.LOCKED and selfupdate.is_locked()
    monkeypatch.setattr(selfupdate, "_git", real)
    _run(app, "remote", "set-url", "origin", str(repos.remote) + ".gone")          # no connection
    assert selfupdate.start(app, Installs()) == selfupdate.LOCKED                  # remembered offline
    _run(app, "remote", "set-url", "origin", str(repos.remote))                    # key restored
    assert selfupdate.start(app, Installs()) == selfupdate.RUN and not selfupdate.is_locked()


def test_a_rewritten_release_history_is_still_followed(repos):
    app = repos.clone()
    _run(repos.dev, "checkout", "--quiet", "--orphan", "fresh")
    repos.write({"app.py": "rebuilt\n"})
    repos.release("rewritten")
    assert selfupdate.update(app, Installs()) == "updated"
    assert (app / "app.py").read_text() == "rebuilt\n" and (app / "data" / "prices.csv").exists()


def test_update_prices_checks_the_key(monkeypatch, repos):
    app = repos.clone()
    assert selfupdate.check_access(app) == "ok"
    real = selfupdate._git
    monkeypatch.setattr(selfupdate, "_git", lambda root, *args, **kw: REFUSED if args[0] == "ls-remote"
                        else real(root, *args, **kw))
    assert selfupdate.check_access(app) == "refused" and selfupdate.locked_for_app(app)


# --- connect ----------------------------------------------------------------------------------------------

def _fake_key():
    selfupdate.key_path().write_text("private key")
    Path(str(selfupdate.key_path()) + ".pub").write_text("ssh-ed25519 AAAATEST asx-range-scanner pc\n")


def test_connect_turns_an_unzipped_copy_into_a_self_updating_one(repos, tmp_path, capsys):
    unzipped = tmp_path / "unzipped"
    unzipped.mkdir()
    (unzipped / "app.py").write_text("from the zip\n")
    (unzipped / "data").mkdir()
    (unzipped / "data" / "prices.csv").write_text("downloaded\n")
    pages, prompts = [], []
    _run(repos.dev, "push", "--quiet", str(repos.remote), ":refs/heads/stable")   # no release yet at first

    def ask(prompt):
        prompts.append(prompt)
        if len(prompts) == 2:                                                    # the owner releases meanwhile
            _run(repos.dev, "push", "--quiet", str(repos.remote), "HEAD:refs/heads/stable")
        return ""

    code = selfupdate.connect(unzipped, str(repos.remote), make_key=_fake_key, ask=ask, open_page=pages.append,
                              install=Installs())
    out = capsys.readouterr().out
    assert code == 0 and "ssh-ed25519 AAAATEST" in out and "no 'stable' release" in out
    assert repos.head(unzipped) == repos.head(repos.remote) and (unzipped / "app.py").read_text() == "v1\n"
    assert (unzipped / "data" / "prices.csv").read_text() == "downloaded\n"
    assert pages == []                                                           # not a GitHub repository
    assert selfupdate.known_hosts_path().read_text().count("github.com ") == 3
    assert selfupdate.managed(unzipped) and selfupdate.start(unzipped, Installs()) == selfupdate.RUN


def test_connect_opens_github_s_deploy_key_page_and_can_be_stopped(monkeypatch, tmp_path):
    folder = tmp_path / "unzipped"
    folder.mkdir()
    pages = []
    monkeypatch.setattr(selfupdate, "_copy_to_clipboard", lambda text: True)
    code = selfupdate.connect(folder, "you/asx-app", make_key=_fake_key, ask=lambda prompt: "q",
                              open_page=pages.append, install=Installs())
    assert code == 1 and not (folder / ".git").exists()
    assert pages == ["https://github.com/you/asx-app/settings/keys/new"]


# --- review fixes -----------------------------------------------------------------------------------------

def test_ssh_reads_only_the_key_and_pinned_hosts_even_with_spaces_in_the_path(monkeypatch, tmp_path):
    if shutil.which("ssh") is None or shutil.which("sh") is None:
        pytest.skip("needs ssh and sh")
    monkeypatch.setenv("RANGESCAN_STATE_DIR", str(tmp_path / "ASX Range Scanner"))
    selfupdate.key_path().parent.mkdir(parents=True)
    selfupdate.key_path().write_text("placeholder")                        # ssh drops a missing key file
    # Git runs GIT_SSH_COMMAND through a shell; -G prints the settings ssh would use, connecting to nothing
    shown = subprocess.run(["sh", "-c", selfupdate.ssh_command() + " -G github.com"], capture_output=True,
                           text=True).stdout.lower()
    key = selfupdate.key_path().as_posix().lower()
    assert f"identityfile {key}" in shown and shown.count("identityfile ") == 1      # no ~/.ssh/config keys
    assert "stricthostkeychecking true" in shown and "batchmode yes" in shown
    assert selfupdate.known_hosts_path().as_posix().lower() in shown


def test_only_the_folder_connect_set_up_is_managed(repos, tmp_path):
    app = repos.clone()
    other = tmp_path / "owner_copy"
    _run(tmp_path, "clone", "--quiet", "-b", "stable", str(repos.remote), str(other))
    assert selfupdate.managed(app) and not selfupdate.managed(other)        # same key, another folder
    assert selfupdate.start(other, Installs()) == selfupdate.RUN and not selfupdate.locked_for_app(other)


def test_connect_will_not_take_over_another_repository_or_unsaved_work(repos, tmp_path):
    other = tmp_path / "work"
    _run(tmp_path, "clone", "--quiet", "-b", "stable", str(repos.remote), str(other))
    _run(other, "remote", "set-url", "origin", "git@github.com:someone/else.git")
    assert selfupdate.connect(other, str(repos.remote), make_key=_fake_key, ask=lambda p: pytest.fail("asked"),
                              open_page=lambda page: None, install=Installs()) == 1
    _run(other, "remote", "set-url", "origin", str(repos.remote))
    (other / "app.py").write_text("unsaved\n")
    assert selfupdate.connect(other, str(repos.remote), make_key=_fake_key, ask=lambda p: pytest.fail("asked"),
                              open_page=lambda page: None, install=Installs()) == 1
    assert (other / "app.py").read_text() == "unsaved\n"


def test_deleting_the_switch_off_file_does_not_switch_the_app_on(repos):
    app = repos.clone()
    repos.write({"SWITCHED_OFF": "off\n"})
    repos.release("switched off")
    assert selfupdate.start(app, Installs()) == selfupdate.LOCKED
    (app / "SWITCHED_OFF").unlink()
    assert selfupdate.start(app, Installs()) == selfupdate.LOCKED and selfupdate.locked_for_app(app)


def test_a_lock_left_by_a_crash_does_not_stop_updates_for_good(repos):
    import os
    import time
    app = repos.clone()
    stale = app / ".git" / "index.lock"
    stale.write_text("")
    old = time.time() - selfupdate.STALE_SECONDS - 60
    os.utime(stale, (old, old))
    repos.write({"app.py": "v2\n"})
    repos.release("second")
    assert selfupdate.update(app, Installs()) == "updated" and not stale.exists()


def test_two_starts_at_once_do_not_both_update(repos):
    app = repos.clone()
    busy = selfupdate.state_dir() / "updating"
    busy.write_text("")
    repos.write({"app.py": "v2\n"})
    repos.release("second")
    assert selfupdate.update(app, Installs()) == "busy" and (app / "app.py").read_text() == "v1\n"
    busy.unlink()
    assert selfupdate.update(app, Installs()) == "updated" and not busy.exists()


def test_a_fault_on_the_pc_never_locks(monkeypatch, repos):
    app = repos.clone()
    real = selfupdate._git
    bad_key = subprocess.CompletedProcess([], 128, "", "Load key \"key\": bad permissions\n"
                                                       "git@github.com: Permission denied (publickey).")
    monkeypatch.setattr(selfupdate, "_git", lambda root, *args, **kw: bad_key if args[0] in ("fetch", "ls-remote")
                        else real(root, *args, **kw))
    assert selfupdate.start(app, Installs()) == selfupdate.RUN and not selfupdate.is_locked()
    assert selfupdate.check_access(app) == "local" and not selfupdate.is_locked()


def test_a_failed_install_at_connect_is_finished_by_the_next_start(repos, tmp_path):
    folder = tmp_path / "unzipped"
    folder.mkdir()
    assert selfupdate.connect(folder, str(repos.remote), make_key=_fake_key, ask=lambda p: "",
                              open_page=lambda page: None, install=Installs(ok=False)) == 0
    assert selfupdate._install_pending().exists()
    later = Installs()
    assert selfupdate.start(folder, later) == selfupdate.RUN and later.calls == 1
    assert not selfupdate._install_pending().exists()


def test_the_command_line(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(selfupdate, "start", lambda root: calls.append(("start", root)) or 0)
    monkeypatch.setattr(selfupdate, "connect", lambda root, repo: calls.append(("connect", repo)) or 0)
    assert selfupdate.main(["start"]) == 0 and selfupdate.main(["connect", "you/app"]) == 0
    assert [c[0] for c in calls] == ["start", "connect"] and calls[1][1] == "you/app"
    assert calls[0][1] == Path(selfupdate.__file__).resolve().parents[1]
    assert selfupdate.main(["connect"]) == 2 and "Usage" in capsys.readouterr().out


def test_connect_explains_a_key_that_cannot_be_made(tmp_path, capsys):
    folder = tmp_path / "unzipped"
    folder.mkdir()

    def fails():
        raise RuntimeError('Saving key "C:/x/key" failed: No such file or directory')

    assert selfupdate.connect(folder, "you/asx-app", make_key=fails, ask=lambda p: pytest.fail("asked"),
                              open_page=lambda page: pytest.fail("opened"), install=Installs()) == 1
    assert "Could not make the access key" in capsys.readouterr().out and not (folder / ".git").exists()


def test_connect_refuses_the_microsoft_store_python(monkeypatch, tmp_path, capsys):
    folder = tmp_path / "unzipped"
    folder.mkdir()
    store = r"C:\Program Files\WindowsApps\PythonSoftwareFoundation.Python.3.13_3.13.1_x64__qbz5n2kfra8p0"
    monkeypatch.setattr(selfupdate.sys, "base_prefix", store)
    assert selfupdate.connect(folder, "you/asx-app", make_key=lambda: pytest.fail("key made"),
                              ask=lambda p: pytest.fail("asked"), open_page=lambda page: None,
                              install=Installs()) == 1
    assert "Microsoft Store's Python" in capsys.readouterr().out


def test_the_real_key_maker_reports_ssh_keygen_s_message(monkeypatch):
    monkeypatch.setattr(selfupdate.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 1, "", 'Saving key "C:/x/key" failed: No such file or directory\n'))
    with pytest.raises(RuntimeError, match="Saving key"):
        selfupdate._make_key()


def test_a_state_folder_from_before_the_rename_is_moved_across(tmp_path):
    old = tmp_path / selfupdate.OLD_APP_FOLDER / "access"
    old.mkdir(parents=True)
    (old / "key").write_text("private key")
    (tmp_path / selfupdate.OLD_APP_FOLDER / "managed_folder.txt").write_text("C:/app")
    folder = selfupdate._moved_from_old_name(tmp_path)
    assert folder == tmp_path / selfupdate.APP_FOLDER and (folder / "access" / "key").read_text() == "private key"
    assert (folder / "managed_folder.txt").exists() and not (tmp_path / selfupdate.OLD_APP_FOLDER).exists()
    assert selfupdate._moved_from_old_name(tmp_path) == folder                 # nothing to move the next time


def test_each_start_says_what_it_did(repos, tmp_path, capsys):
    app = repos.clone()
    selfupdate.start(app, Installs())
    assert "Checking for updates" in capsys.readouterr().out
    repos.write({"app.py": "v2\n"})
    repos.release("second")
    selfupdate.start(app, Installs())
    assert "Updated to the latest version." in capsys.readouterr().out
    other = tmp_path / "other"
    _run(tmp_path, "clone", "--quiet", "-b", "stable", str(repos.remote), str(other))
    assert selfupdate.start(other, Installs()) == selfupdate.RUN
    assert f"set up for another folder ({app.resolve()})" in capsys.readouterr().out
