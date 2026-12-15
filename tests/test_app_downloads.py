"""What the desktop window does with a download (`HostWindow._save_download`): it asks where, takes
only what the page made or its own server sent, and never lets the page choose the folder."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest


class FakeDownload:
    """The parts of `QWebEngineDownloadRequest` the handler uses, recording what it was told."""

    def __init__(self, url: str, name: str, page: object) -> None:
        self._url, self._name, self._page = url, name, page
        self.said: list[str] = []

    def page(self) -> object:
        return self._page

    def url(self) -> Any:  # Any: QUrl, imported where Qt is known to be there
        from PySide6.QtCore import QUrl

        return QUrl(self._url)

    def suggestedFileName(self) -> str:
        return self._name

    def setDownloadDirectory(self, path: str) -> None:
        self.said.append(f"in {Path(path).as_posix()}")

    def setDownloadFileName(self, name: str) -> None:
        self.said.append(f"as {name}")

    def accept(self) -> None:
        self.said.append("accept")

    def cancel(self) -> None:
        self.said.append("cancel")


def _run(
    monkeypatch: pytest.MonkeyPatch, url: str, name: str, chosen: str, other: bool = False
) -> tuple[list[str], list[str]]:
    """What was asked of the user, and what the download was told."""
    host = pytest.importorskip("stokes.app.host", exc_type=ImportError)
    from PySide6.QtCore import QUrl

    asked: list[str] = []

    def ask(_parent: object, _title: str, start: str, _kinds: str) -> tuple[str, str]:
        asked.append(Path(start).name)
        return chosen, ""

    monkeypatch.setattr(host.QFileDialog, "getSaveFileName", staticmethod(ask))
    page = object()
    view = SimpleNamespace(url=lambda: QUrl("http://127.0.0.1:8123/?token=t"), page=lambda: page)
    download = FakeDownload(url, name, object() if other else page)
    host.HostWindow._save_download(SimpleNamespace(view=view), download)
    return asked, download.said


BLOB = "blob:http://127.0.0.1:8123/1f0c"


def test_a_picture_the_page_made_goes_where_the_user_says(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chosen = tmp_path / "figures" / "a.png"
    asked, said = _run(monkeypatch, BLOB, "duct-view.png", str(chosen))
    assert asked == ["duct-view.png"]
    assert said == [f"in {chosen.parent.as_posix()}", "as a.png", "accept"]


def test_the_report_from_its_own_server_is_taken(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url = "http://127.0.0.1:8123/api/results/report/r_00000001?written=1"
    _asked, said = _run(monkeypatch, url, "r.html", str(tmp_path / "r.html"))
    assert said[-1] == "accept"


def test_a_cancel_and_another_server_drop_it(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _run(monkeypatch, BLOB, "a.png", "") == (["a.png"], ["cancel"])
    assert _run(monkeypatch, "http://127.0.0.1:9/a.exe", "a.exe", "x") == ([], ["cancel"])
    assert _run(monkeypatch, "https://example.com/a.exe", "a.exe", "x") == ([], ["cancel"])


def test_a_suggested_name_cannot_carry_a_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("../../start/a.bat", "..\\..\\start\\a.bat", "C:\\start\\a.bat"):
        assert _run(monkeypatch, BLOB, name, "")[0] == ["a.bat"]
    assert _run(monkeypatch, BLOB, "", "")[0] == ["stokes-export"]


def test_another_windows_download_is_left_to_it(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _run(monkeypatch, BLOB, "a.png", "x", other=True) == ([], [])
