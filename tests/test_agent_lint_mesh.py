"""A staged mesh over the scan limit: every byte is read, against a closed grammar."""

from __future__ import annotations

from pathlib import Path

import pytest

from stokes_agent import lint

HEAD = b"FoamFile\n{\n    format ascii;\n    class labelList;\n    object owner;\n}\n\n"


@pytest.fixture(autouse=True)
def _small_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Small enough that a test's file passes the limit and several blocks."""
    monkeypatch.setattr(lint, "MAX_SCAN_BYTES", 2048)
    monkeypatch.setattr(lint, "STL_BLOCK_BYTES", 512)


def _lint(tmp_path: Path, rel: str, data: bytes) -> list[lint.Finding]:
    path = tmp_path / "file"
    path.write_bytes(data)
    return lint.lint_file(rel, path)


def _numbers(count: int = 2000) -> bytes:
    return b"%d\n(\n" % count + b"\n".join(b"%d" % n for n in range(count)) + b"\n)\n"


@pytest.mark.parametrize("name", ["points", "faces", "owner", "neighbour"])
def test_numbers_pass(tmp_path: Path, name: str) -> None:
    assert _lint(tmp_path, f"constant/polyMesh/{name}", HEAD + _numbers()) == []


def test_cell_zones_keep_their_names(tmp_path: Path) -> None:
    body = b"1\n(\nwater\n{\n type cellZone;\n cellLabels List<label> " + _numbers() + b";\n}\n)\n"
    assert _lint(tmp_path, "constant/polyMesh/cellZones", HEAD + body) == []


@pytest.mark.parametrize("bad", [b"#calc", b'"a"', b"$x", b"/etc", b"abc", b"\x00", b"{"])
@pytest.mark.parametrize("where", [0.0, 0.5, 1.0])
def test_anything_else_is_found_wherever_it_is(tmp_path: Path, bad: bytes, where: float) -> None:
    body = _numbers()
    cut = int(where * len(body))
    found = _lint(tmp_path, "constant/polyMesh/owner", HEAD + body[:cut] + bad + body[cut:])
    assert len(found) == 1
    assert found[0].token == bad[:1].decode()
    if where == 1.0:
        assert found[0].line == (HEAD + body).count(b"\n") + 1


@pytest.mark.parametrize("bad", [b"#calc", b'"a"', b"$x", b"/etc", b"\x00"])
def test_a_zone_name_is_no_way_in(tmp_path: Path, bad: bytes) -> None:
    body = b"1\n(\n" + bad + b"\n{\n cellLabels List<label> " + _numbers() + b";\n}\n)\n"
    assert _lint(tmp_path, "constant/polyMesh/cellZones", HEAD + body)


def test_the_header_is_linted_and_needed(tmp_path: Path) -> None:
    rel = "constant/polyMesh/owner"
    assert _lint(tmp_path, rel, _numbers())
    assert _lint(tmp_path, rel, b'FoamFile\n{\n    #include "/etc/passwd"\n}\n' + _numbers())


@pytest.mark.parametrize(
    "rel", ["constant/polyMesh/sets/owner", "system/owner", "constant/water/polyMesh/owner"]
)
def test_other_paths_keep_the_limit(tmp_path: Path, rel: str) -> None:
    found = _lint(tmp_path, rel, HEAD + _numbers())
    assert "scan limit" in found[0].why


def test_there_is_a_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lint, "MAX_MESH_FILE_BYTES", 4096)
    assert "limit" in _lint(tmp_path, "constant/polyMesh/owner", HEAD + _numbers())[0].why
