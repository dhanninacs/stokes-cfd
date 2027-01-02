"""The sign-in's renewing token, in the operating system's credential store.

Never in a file, a log, a project or a command's answer. On a computer without a store the token
stays in this process, and the user signs in again next time.

* Windows: Credential Manager, as ``stokes/cloud``, for this account on this computer only
* Linux: the secret service, through ``secret-tool``
"""

from __future__ import annotations

import shutil
import subprocess
import sys

TARGET = "stokes/cloud"
#: Windows keeps at most 2560 bytes in one credential.
MAX_TOKEN = 2000


class Keep:
    """One token: read, replaced or removed."""

    def __init__(self) -> None:
        self._memory = ""

    def read(self) -> str:
        return self._memory or _read()

    def write(self, token: str) -> bool:
        """Whether it will still be there after this process ends."""
        kept = len(token) <= MAX_TOKEN and token.isascii() and _write(token)
        self._memory = "" if kept else token
        return kept

    def remove(self) -> None:
        self._memory = ""
        _remove()


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _GENERIC = 1
    _LOCAL_MACHINE = 2

    class _Credential(ctypes.Structure):
        _fields_ = (
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        )

    _library = ctypes.WinDLL("advapi32", use_last_error=True)
    _library.CredReadW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(_Credential)),
    )
    _library.CredReadW.restype = wintypes.BOOL
    _library.CredWriteW.argtypes = (ctypes.POINTER(_Credential), wintypes.DWORD)
    _library.CredWriteW.restype = wintypes.BOOL
    _library.CredDeleteW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
    _library.CredDeleteW.restype = wintypes.BOOL
    _library.CredFree.argtypes = (ctypes.c_void_p,)

    def _read() -> str:
        pointer = ctypes.POINTER(_Credential)()
        if not _library.CredReadW(TARGET, _GENERIC, 0, ctypes.byref(pointer)):
            return ""
        try:
            found = pointer.contents
            blob = ctypes.string_at(found.CredentialBlob, found.CredentialBlobSize)
        finally:
            _library.CredFree(pointer)
        return blob.decode("ascii", errors="ignore")

    def _write(token: str) -> bool:
        blob = (ctypes.c_ubyte * len(token)).from_buffer_copy(token.encode("ascii"))
        made = _Credential(
            Type=_GENERIC,
            TargetName=TARGET,
            CredentialBlobSize=len(token),
            CredentialBlob=ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte)),
            Persist=_LOCAL_MACHINE,
            UserName="stokes",
        )
        return bool(_library.CredWriteW(ctypes.byref(made), 0))

    def _remove() -> None:
        _library.CredDeleteW(TARGET, _GENERIC, 0)

else:
    _ATTRIBUTES = ["service", "stokes", "account", "cloud"]

    def _tool(arguments: list[str], text: str = "") -> subprocess.CompletedProcess[str] | None:
        tool = shutil.which("secret-tool")
        if tool is None:
            return None
        try:
            # The token goes in on standard input: an argument could be read by other programs.
            return subprocess.run(  # noqa: S603 - an absolute path, an argv list, no shell
                [tool, *arguments],
                input=text,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None

    def _read() -> str:
        done = _tool(["lookup", *_ATTRIBUTES])
        return done.stdout.strip() if done is not None and done.returncode == 0 else ""

    def _write(token: str) -> bool:
        done = _tool(["store", "--label=Stokes Cloud", *_ATTRIBUTES], token)
        return done is not None and done.returncode == 0

    def _remove() -> None:
        _tool(["clear", *_ATTRIBUTES])
