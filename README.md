<p align="center">
  <img src="docs/assets/logo.png" width="88" alt="Stokes logo">
</p>

<h1 align="center">Stokes</h1>

<p align="center">
  <b>CAD in. Results out.</b><br>
  A desktop GUI for OpenFOAM&nbsp;14 on Windows and Linux, built so an AI agent can drive it.
</p>

<p align="center">
  <a href="https://dhanninacs.github.io/stokes-cfd/">Website</a> ·
  <a href="docs/INSTALL-WINDOWS.md">Install on Windows</a> ·
  <a href="docs/INSTALL-LINUX.md">Install on Linux</a> ·
  <a href="https://github.com/dhanninacs/stokes-cfd/releases">Releases</a> ·
  <a href="https://www.linkedin.com/company/stokes-cfd/">LinkedIn</a>
</p>

<p align="center">
  <a href="https://dhanninacs.github.io/stokes-cfd/"><img src="docs/images/agent-poster.jpg" width="900" alt="An AI agent setting up a city-block wind study in Stokes: the agent's session on the left, Stokes on the right"></a>
</p>

- **Model or import.** STEP, or sketches, booleans, patterns and lattices in the app.
- **Preview on the GPU.** A lattice-Boltzmann look at the flow before you mesh.
- **Mesh and solve.** snappyHexMesh, cfMesh or Gmsh; OpenFOAM on CPU cores, or gpuSimpleFoam on one NVIDIA GPU.
- **Agent-ready.** Every step is an API call, with an MCP server and a [Claude Code plugin](connectors/claude-code).
- **Native on Windows.** Through [FoamWin](https://github.com/dhanninacs/foamWin), with no WSL.

> [!NOTE]
> This branch holds the docs and the website. For the code, clone your platform's branch:
> `git clone -b windows https://github.com/dhanninacs/stokes-cfd.git` (or `-b linux`).

Free for noncommercial use under [PolyForm Noncommercial](LICENSE); commercial licences [on request](https://dhanninacs.github.io/stokes-cfd/#get-in-touch).
Pre-alpha, runs from source. If it saves you time, [buy me a coffee](https://buymeacoffee.com/csdhan).

<sub>OPENFOAM® is a registered trade mark of OpenCFD Limited. Stokes is not approved or endorsed by OpenCFD Limited or the OpenFOAM Foundation.</sub>
