"""The key pair Stokes logs in to its hosts with (ADR-0062, M2).

One dedicated ed25519 pair under `$STOKES_HOME/ssh/`, made by `ssh-keygen` on this computer and
used for nothing else. Dedicated, so installing it on a cloud machine does not hand that machine
a key that opens anything but Stokes hosts, and removing it there is one line.

**The private key is never read here, and never leaves the file.** This module asks `ssh-keygen`
to make it, checks who can read it, and returns the PUBLIC half and its fingerprint. Nothing
logs, returns or copies the private file's content.

**No passphrase**, because every ssh call Stokes makes is `BatchMode=yes` and a prompt is a
failure (`ssh_hosts.strict_options`). What protects the key is the file's permissions and the
account it sits in, which is why they are checked rather than assumed.

Headless; `ssh-keygen` is run with an argv list, no shell.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import stat
from pathlib import Path
from typing import Any

from stokes.log import fields, get_logger
from stokes.run.ssh import SshError, run_local
from stokes.run.ssh_hosts import HostError, check_key

log = get_logger(__name__)

#: The folder inside `$STOKES_HOME`, and the pair's file names (ssh's own convention).
KEY_FOLDER = "ssh"
KEY_NAME = "id_ed25519"
#: The comment in the public key. **Fixed**, because `ssh-keygen`'s default is `user@machine`,
#: which would put this computer's name and the user's into every host's `authorized_keys`.
KEY_COMMENT = "stokes-host-key"
#: The largest public key file this will read; an ed25519 line is about 100 bytes.
MAX_PUBLIC_BYTES = 4096
#: The permission bits a private key may not carry (group or other, any of them).
FORBIDDEN_BITS = 0o077


def key_path(home: Path | None = None) -> Path:
    """`$STOKES_HOME/ssh/id_ed25519`."""
    from stokes.workspace.merge import stokes_home

    return (home if home is not None else stokes_home()) / KEY_FOLDER / KEY_NAME


def ensure_key(home: Path | None = None) -> dict[str, Any]:
    """Make the pair when there is none, and return the public half.

    `{"created", "key", "key_usable", "public_key", "fingerprint", "type", "install"}`. `key` is
    the private key's PATH, spelled as `host.add` takes it; `key_usable` says whether that
    spelling passes `check_key` (a folder with a space in it does not), with the reason in
    `key_problem` when it does not. An existing key is never replaced.
    """
    private = key_path(home)
    public = private.with_name(private.name + ".pub")
    tool = shutil.which("ssh-keygen")
    if tool is None:
        raise SshError(
            "this computer has no ssh-keygen; install the OpenSSH client",
            code="host.ssh_unavailable",
        )
    created = False
    if not private.is_file():
        _make(tool, private)
        created = True
    elif not public.is_file():
        _write_public(tool, private, public)
    _narrow(private)
    line = _public_line(public)
    spelled = private.as_posix()
    problem = ""
    try:
        check_key(spelled)
    except HostError as exc:
        problem = str(exc)
    log.info("the host key pair is ready", extra=fields(created=created))
    return {
        "created": created,
        "key": spelled,
        "key_usable": not problem,
        "key_problem": problem,
        "public_key": line,
        "fingerprint": _fingerprint(tool, public),
        "type": line.split()[0] if line else "",
        "install": (
            "Add the public_key line to ~/.ssh/authorized_keys of the account on the host "
            "(mode 0600, the folder 0700), then give `key` to host.add."
        ),
    }


def new_pair(private: Path) -> str:
    """Make a pair for one cloud machine at ``private``; its public line comes back.

    Same rules as Stokes' own key: ed25519, no passphrase, no name of this computer in it, readable
    by its owner only. The caller deletes it with the machine.
    """
    tool = shutil.which("ssh-keygen")
    if tool is None:
        raise SshError(
            "this computer has no ssh-keygen; install the OpenSSH client",
            code="host.ssh_unavailable",
        )
    _make(tool, private)
    _narrow(private)
    return _public_line(private.with_name(private.name + ".pub"))


def _make(tool: str, private: Path) -> None:
    """Run `ssh-keygen` for a new pair in a folder only this account can read."""
    folder = private.parent
    folder.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        folder.chmod(0o700)
    # **A half-made pair is removed first.** A public file without its private one is a leftover of
    # an interrupted run, and `ssh-keygen` would stop to ask whether to overwrite it.
    with contextlib.suppress(OSError):
        private.with_name(private.name + ".pub").unlink()
    result = run_local(
        [tool, "-q", "-t", "ed25519", "-N", "", "-C", KEY_COMMENT, "-f", str(private)],
        timeout=60.0,
    )
    if result.returncode != 0 or not private.is_file():
        # ssh-keygen's stderr names paths, never key material.
        raise SshError(
            f"ssh-keygen could not make the key: {(result.stderr or '').strip()[:200]}",
            code="host.keygen_failed",
        )


def _write_public(tool: str, private: Path, public: Path) -> None:
    """Derive a missing `.pub` from the private key (`ssh-keygen -y` prints the public half)."""
    result = run_local([tool, "-y", "-f", str(private)], timeout=60.0)
    line = result.stdout.strip()
    if result.returncode != 0 or len(line.split()) < 2:
        raise SshError(
            "the key file exists but ssh-keygen cannot read a public key from it; move it away "
            "and call host.keygen again",
            code="host.keygen_failed",
        )
    public.write_text(f"{line} {KEY_COMMENT}\n", encoding="utf-8")


def _narrow(private: Path) -> None:
    """Keep the private key to its owner, and refuse to go on when that cannot be done.

    Windows has no mode bits in this sense (`os.stat` approximates them); the file inherits the
    profile folder's access list there, which is the account's own.
    """
    if os.name == "nt":  # pragma: no cover - depends on the platform
        return
    mode = stat.S_IMODE(private.stat().st_mode)
    if mode & FORBIDDEN_BITS:
        private.chmod(0o600)
        mode = stat.S_IMODE(private.stat().st_mode)
    if mode & FORBIDDEN_BITS:
        raise SshError(
            f"{private} is readable by other users (mode {mode:04o}) and could not be narrowed; "
            "ssh would refuse it",
            code="host.keygen_failed",
        )


def _public_line(public: Path) -> str:
    """The one line of the public key file, checked to be one."""
    try:
        with public.open("rb") as handle:
            raw = handle.read(MAX_PUBLIC_BYTES)
    except OSError as exc:
        raise SshError(f"cannot read {public}: {exc}", code="host.keygen_failed") from exc
    lines = [line.strip() for line in raw.decode("utf-8", errors="replace").splitlines()]
    lines = [line for line in lines if line]
    if len(lines) != 1 or not lines[0].startswith(("ssh-", "ecdsa-")) or len(lines[0].split()) < 2:
        raise SshError(f"{public} is not a public key file", code="host.keygen_failed")
    return lines[0]


def _fingerprint(tool: str, public: Path) -> str:
    """`SHA256:...` of the public key, as `ssh-keygen -lf` prints it."""
    result = run_local([tool, "-lf", str(public), "-E", "sha256"], timeout=60.0)
    for word in result.stdout.split():
        if word.startswith("SHA256:"):
            return word
    raise SshError(f"cannot fingerprint {public}", code="host.keygen_failed")
