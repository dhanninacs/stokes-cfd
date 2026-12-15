# The Windows installer

`build.py` compiles Stokes with Nuitka and packs it with Inno Setup (ADR-0009). `check.py` then
checks the compiled folder. The workflow `windows-installer.yml` runs both on GitHub's Windows
machine, which has the MSVC compiler.

**State (2026-12-16): the recipe builds an unsigned installer on GitHub's Windows machine, in about
2 h 15 min.** `check.py` passed on the compiled application: its files are there, the MCP server
answers and the geometry helper starts. Nobody has installed it or opened its window yet, and it is
not signed.

## Build

On a machine with Python 3.13, MSVC, Rust, Node 24 and Inno Setup 6, with Stokes' extras and Nuitka
installed, `web/dist` built and the shape mesher in `native/implicit-mesh/bin`:

```
python installer/build.py --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
python installer/check.py build/installer/Stokes
```

The result is `build/installer/Stokes-<version>-windows-x64-unsigned.exe` and its SHA-256.

## Sign

The build is unsigned, and an unsigned build is for testing only (owner's decision, 2026-11-21).
Signing needs a code-signing certificate in the publisher's name. Its private key lives in a
hardware token or a cloud signing service, never in this repository or a plain file.

Sign in this order, each with a timestamp, because the installer packs what is already signed:

1. `Stokes.exe` and `stokes-implicit-mesh.exe` in the application folder;
2. the uninstaller, through Inno Setup's `SignTool`;
3. the installer. Then compute the SHA-256 again.

The libraries of other projects (Qt, OCCT, VTK) stay separate files, so that they can be replaced
as the LGPL asks.

## Before a release

- `THIRD-PARTY-NOTICES.md` is from 2026-10-03: bring it up to date with what the build contains.
- Install on a clean Windows machine with no Python, as an ordinary user: open the sample, mesh,
  run with FoamWin, look at the results, save, reopen, uninstall.
- Try the assistant, Fast mode and its Confirm, a STEP import above 8 MB (it uses the helper
  programs), an implicit shape, and an agent in WSL.
- No engine ships with Stokes; FoamWin is installed on its own.
