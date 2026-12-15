"""The on-device assistant (ADR-0010, ADR-0056): a model catalogue (`catalogue`), checked downloads
(`store`), the llama.cpp runtime (`runtime`), an OpenAI-compatible client (`provider`) and the
tool-use loop over the MCP tools (`agent`). Its commands (`assistant.*`, `commands`) are
registered by the server (`stokes.server.app`); the API may not import
this package.

Import rule: headless, stdlib only (plus `stokes.api` and `stokes.mcp` in `agent`); a client of
stokes.api.
"""
