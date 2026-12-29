"""The wiki's pages, made from StokesMesh's own guides so that there is one text to keep right.

    python docs/_wiki/make.py ../StokesMesh [path of stokesmesh]

Run it when the guides change, and commit what it writes: docs/wiki/*.md, and find.json for the search box, which needs the
program itself. Edit the guides in the StokesMesh repository, not the pages here.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = "https://github.com/dhanninacs/StokesMesh"
#: What the guides have that the current FoamWin does not, said on these pages. Empty when there is nothing.
NEWER = {"COMMANDS.md": "This page describes the newest source. FoamWin win.26 does not have `surface-wrap --sheet` yet, "
                        "and its own `stokesmesh commands` says less than this page.",
         "BENCHMARKS.md": "Measured on 29 December 2026 with the newest source. FoamWin win.26 and older lack the last fixes to layers, "
                          "polyhedra and wrapping, so the harder shapes can come out worse there.",
         "SETTINGS.md": "This page describes the newest source. Leaving out layers that would fold is not in FoamWin win.26 yet.",
         "FILLING.md": "This page describes the newest source. Keeping tetrahedra where polyhedra do not fit is not in FoamWin win.26 yet.",
}
HERE = Path(__file__).resolve().parents[1]

#: guide: (page, title, description)
PAGES = {
    "START.md": ("first-mesh", "Your first mesh with StokesMesh",
                 "From an STL file to a checked OpenFOAM 14 mesh in ten minutes with StokesMesh, on Windows or Linux: check the surface, make even triangles, fill with layers, check the mesh."),
    "FILLING.md": ("filling", "Filling from a surface mesh",
                   "How stokesmesh fill makes tetrahedra, hexcore, polyhedra, poly-hexcore and hexahedra from a surface mesh, with boundary layers, refinement, periodic sides and several bodies."),
    "COMMANDS.md": ("commands", "Every stokesmesh command",
                    "Reference for the stokesmesh command line: each of its commands with an example, and every option with what it takes, its default and what it does."),
    "MESHDICT.md": ("meshdict", "Every meshDict setting",
                    "Reference for system/meshDict in OpenFOAM 14: cell sizes, refinement, boundary layers, patch names and the programs cartesianMesh, tetMesh and pMesh that read it."),
    "SETTINGS.md": ("new-settings", "What StokesMesh adds to meshDict",
                    "The meshDict settings StokesMesh adds to cfMesh: exact first layer height, total thickness, sizing by curvature and gaps, swept meshes, structured blocks and marked lines."),
    "TROUBLESHOOTING.md": ("troubleshooting", "When something goes wrong",
                           "What StokesMesh, cartesianMesh and checkMesh messages mean and what to do: open surfaces, crossings, missing layers, skewed or inside-out cells, and memory."),
    "FOR-AGENTS.md": ("for-agents", "StokesMesh for agents and scripts",
                      "How an AI agent or a script steers StokesMesh: JSON output that says what can be changed, what is wrong with a mesh, where, and what to try next."),
    "SCALING.md": ("large-meshes", "Large meshes: time and memory",
                   "Measured time and memory of StokesMesh up to 50 million cells, and how to split a mesh piece by piece past a billion cells."),
    "BENCHMARKS.md": ("benchmarks", "StokesMesh on the usual test shapes",
                      "StokesMesh on the shapes cfMesh and snappyHexMesh are usually shown with: a motorbike, cars, ships, a propeller, pipes and buildings. Cells, time, memory and mesh quality."),
}

#: page: what the browser tab and search results say, where the heading alone says too little
SEARCH = {
    "filling": "Hexcore, polyhedral and tetrahedral meshing from an STL",
    "commands": "stokesmesh command reference: every command and option",
    "meshdict": "cfMesh meshDict reference: every setting",
    "new-settings": "First layer height and other new meshDict settings",
    "troubleshooting": "OpenFOAM mesh errors: checkMesh and cfMesh messages",
    "large-meshes": "Large OpenFOAM meshes: time and memory to 50M cells",
    "benchmarks": "StokesMesh benchmarks: motorbike, cars, ships and more",
}


def link(match):
    """A link between guides goes to the page here, and any other into the repository."""
    text, to = match[1], match[2]
    if to.startswith(("#", "http")):
        return match[0]
    path, _, place = to.partition("#")
    place = "#" + place if place else ""
    if path in PAGES:
        text = PAGES[path][1] if text == path else text
        return f"[{text}]({PAGES[path][0]}.html{place})"
    clean = path[3:] if path.startswith("../") else "docs/" + path
    kind = "blob" if "." in clean.rsplit("/", 1)[-1] else "tree"
    return f"[{text}]({REPO}/{kind}/main/{clean}{place})"


def page(guide, folder):
    name, title, says = PAGES[guide]
    text = (folder / "docs" / guide).read_text(encoding="utf-8")
    text = re.sub(r"\A# .*\n+", "", text)
    text = re.sub(r"<!--.*?-->\n*", "", text, flags=re.S)
    assert "{%" not in text and "{{" not in text, f"{guide}: braces Jekyll would read"
    parts = re.split(r"(```.*?```)", text, flags=re.S)  # code stays as it is
    text = "".join(p if p.startswith("```") else re.sub(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)\)", link, p) for p in parts)
    text = re.sub(r"!\[([^\]]*)\]\((?!http)(?:\.\./)?([^)]+)\)", rf"![\1]({REPO}/raw/main/docs/\2)", text)
    # Kramdown wants an empty line before a list
    text = re.sub(r"(\n[^\n\-|#*>` ][^\n]*)\n(- |\d\. )", r"\1\n\n\2", text)
    if guide in NEWER:
        text = f"{NEWER[guide]}\n{{: .newer}}\n\n{text}"
    front = "---\n" + "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in (("title", title), ("search_title", SEARCH.get(name)), ("description", says), ("source", f"{REPO}/blob/main/docs/{guide}")) if v) + "---\n\n"
    (HERE / "wiki" / f"{name}.md").write_text(front + text, encoding="utf-8", newline="\n")
    return text


def anchor(heading):
    return re.sub(r"[^\w\- ]", "", heading.lower()).strip().replace(" ", "-")


def find(program, texts):
    """What the search box looks through: [name, what it does, address]."""
    out = []
    if program:
        said = subprocess.run([program, "commands", "--json"], capture_output=True, text=True, encoding="utf-8", check=True).stdout
        for c in json.loads(said)["commands"]:
            at = f"commands.html#{c['name']}"
            out.append([c["name"], c["does"], at])
            out += [[f"{c['name']} {k['name']}", k["does"], at] for k in c["options"]]
    for guide in ("MESHDICT.md", "SETTINGS.md"):
        place = ""
        for line in texts[guide].splitlines():
            if line.startswith("#"):
                place = "#" + anchor(line.lstrip("# "))
            cells = [c.strip() for c in line.strip("|").split("|")]
            if line.startswith("| `") and len(cells) > 1:
                for name in re.findall(r"`(\w+)[^`]*`", cells[0]):
                    out.append([name, re.sub(r"[`\[]|\]\([^)]*\)", "", cells[-1]), PAGES[guide][0] + ".html" + place])
    for guide, text in texts.items():
        name, title, says = PAGES[guide]
        out.append([title, says, name + ".html"])
        if guide != "COMMANDS.md":
            out += [[h.replace("`", ""), title, f"{name}.html#{anchor(h)}"] for h in re.findall(r"^## (.+)$", text, re.M)]
    (HERE / "wiki" / "find.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")).replace("],[", "],\n[") + "\n", encoding="utf-8", newline="\n")
    print(len(out), "things to find")


def main():
    folder = Path(sys.argv[1])
    texts = {g: page(g, folder) for g in PAGES if (folder / "docs" / g).exists()}
    print("made", ", ".join(texts))
    if len(sys.argv) > 2:
        find(sys.argv[2], texts)


main()
