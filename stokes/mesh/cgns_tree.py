"""A CGNS file as a tree of named, labelled nodes, read with care (`stokes.mesh.cgns_file`).

CGNS keeps its tree in an HDF5 file by a published layout: a node is a group with the attributes
``name``, ``label`` and ``type``, and its value is the dataset `` data`` in it.

The file is untrusted, and HDF5 can do more than hold numbers. Nothing here leaves the file that was
chosen: a link to another file, a dataset whose values lie in one, and a filter that HDF5 would have
to load a plug-in for are refused, and what a dataset says it holds is added up before it is read.

h5py is imported here only, and only when a file is opened. Headless.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.mesh.fluent_file import MAX_BYTES, VolumeFileError

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    F64 = npt.NDArray[np.float64]
    I64 = npt.NDArray[np.int64]

#: What the datasets read from one file may hold, unpacked: a small file can claim any amount.
MAX_VALUES_BYTES = 16 * 1024**3
#: The filters built into HDF5 itself: deflate, shuffle and the checksum.
_FILTERS = {1, 2, 3}
_HDF5 = b"\x89HDF\r\n\x1a\n"
_TEXT = 4096


class CgnsFileError(VolumeFileError):
    """The file is not a CGNS mesh Stokes can read."""

    code = "mesh.cgns_file"


class Node:
    """One node: its name, its label, its value and the nodes under it."""

    def __init__(self, name: str, group: Any, budget: list[int]) -> None:  # Any: h5py.Group
        self.name = name
        self._group = group
        self._budget = budget
        self.label = self._attribute("label")
        if self._attribute("type") == "LK":
            raise CgnsFileError(
                f"{name!r} is kept in another file; save the mesh as one file without links"
            )

    def _attribute(self, key: str) -> str:
        value = self._group.attrs.get(key, b"")
        return _plain(value if isinstance(value, bytes) else bytes(value))

    def children(self, label: str = "") -> list[Node]:
        """The nodes under this one, or those of one label."""
        import h5py

        out = []
        for key in self._group:
            if key.startswith(" "):
                continue
            if not isinstance(self._group.get(key, getlink=True), h5py.HardLink):
                raise CgnsFileError(f"{key!r} is a link; save the mesh as one file without links")
            held = self._group[key]
            if isinstance(held, h5py.Group):
                node = Node(key, held, self._budget)
                if not label or node.label == label:
                    out.append(node)
        return out

    def first(self, label: str) -> Node | None:
        """The first node of a label, or None."""
        return next(iter(self.children(label)), None)

    def named(self, name: str) -> Node | None:
        """The node of a name, or None."""
        return next((node for node in self.children() if node.name == name), None)

    def text(self) -> str:
        """The value as text; "" for a node with none."""
        held = self._data()
        if held is None or held.size > _TEXT:
            return ""
        return _plain(held[()].tobytes())

    def words(self) -> list[str]:
        """The value as the words of 32 letters the standard writes lists of names in."""
        held = self._data()
        raw = b"" if held is None or held.size > _TEXT else held[()].tobytes()
        return [_plain(raw[at : at + 32]) for at in range(0, len(raw), 32)]

    def whole(self) -> I64:
        """The value as whole numbers, in the order the file has them."""
        import numpy as np

        held = self._data()
        if held is None or held.dtype.kind not in "iu":
            raise CgnsFileError(f"{self.name!r} holds no whole numbers")
        return np.asarray(held[()]).astype(np.int64, copy=False)

    def real(self) -> F64:
        """The value as numbers, in the order the file has them."""
        import numpy as np

        held = self._data()
        if held is None or held.dtype.kind not in "fiu":
            raise CgnsFileError(f"{self.name!r} holds no numbers")
        return np.asarray(held[()]).astype(np.float64, copy=False)

    def _data(self) -> Any:  # Any: h5py.Dataset, or None
        import h5py

        link = self._group.get(" data", getlink=True)
        if link is None:
            return None
        held = self._group[" data"] if isinstance(link, h5py.HardLink) else None
        if not isinstance(held, h5py.Dataset) or held.external or held.is_virtual:
            raise CgnsFileError(f"the values of {self.name!r} are kept in another file")
        made = held.id.get_create_plist()
        if {made.get_filter(k)[0] for k in range(made.get_nfilters())} - _FILTERS:
            raise CgnsFileError(f"{self.name!r} is packed in a way Stokes does not read")
        self._budget[0] -= held.size * held.dtype.itemsize
        if self._budget[0] < 0:
            raise CgnsFileError("the file holds more than Stokes reads")
        return held


@contextmanager
def opened(path: Path) -> Iterator[Node]:
    """The root of the tree, while the file is open; `CgnsFileError` for whatever is wrong in it."""
    import h5py

    if path.stat().st_size > MAX_BYTES:
        raise CgnsFileError(f"the file is larger than {MAX_BYTES // 1024**3} GiB")
    with path.open("rb") as handle:
        head = handle.read(64)
    if b"ADF Database" in head:
        raise CgnsFileError(
            "the file is in the older ADF form of CGNS; turn it into the HDF5 form with the "
            "CGNS tool adf2hdf, or save it again as CGNS/HDF5"
        )
    if not head.startswith(_HDF5):
        raise CgnsFileError("the file is not a CGNS file")
    try:
        with h5py.File(path, "r") as file:
            yield Node("", file, [MAX_VALUES_BYTES])
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as exc:
        raise CgnsFileError(f"the file is damaged: {exc}") from exc


def _plain(raw: bytes) -> str:
    """Text up to its end, without what cannot be printed."""
    words = raw.split(b"\0")[0].decode("utf-8", "replace").strip()
    return "".join(c for c in words if c.isprintable())
