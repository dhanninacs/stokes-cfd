# ADR-0056 · An on-device assistant on a small local model, and an API shaped for agents

**Status:** proposed · 2026-12-13 · (ADR-0010, decisions L1, L2, J4)

## Context

Two agent-driven demos (a turbine-room and a data-hall cooling study, 2026-12) showed where an
agent loses time and context in Stokes: a face found by position cost three calls, a pair of
boundaries three, a job's end a poll every few seconds, the case state ten reads, a misspelled
command a 250-name error, and the results view needed a human click. ADR-0010 planned an embedded
assistant (M6) with local OpenAI-compatible servers among its providers; nothing was built. Small
open models now call tools: Qwen 3.5 9B reports 66.1 and 4B 50.3 on BFCL-v4 (Apache-2.0; Qwen's own
figures as reported by third parties, with little independent measurement and none on Stokes),
and llama.cpp's `llama-server` (MIT) runs them on one consumer GPU with an OpenAI-compatible API.

## Decision

1. **The assistant runs a small local model by default.** A curated catalogue
   (`stokes/llm/catalogue.py`): Qwen 3.5 4B (compact), 9B (recommended), 9B 8-bit, and Qwen 3.6
   35B-A3B (large MoE), each one GGUF file pinned by size and SHA-256. The Assistant panel offers
   them in a drop-down with their size and whether they fit the GPU, and suggests the most capable
   that fits. **The choice rests on published scores, not on a measurement of ours**: which model
   is most accurate on Stokes' own tasks is unverified until the benchmark in Consequences is run.
2. **Downloads are checked and per user.** Models and the llama.cpp runtime (Windows CUDA 12.4
   build, pinned b13171 archives) go to `%LOCALAPPDATA%/Stokes/assistant` (`STOKES_ASSISTANT_DIR`),
   only from Hugging Face and GitHub over HTTPS, kept only when size and digest match.
3. **The runtime is a separate program tuned for speed.** `llama-server` on 127.0.0.1 with a random
   key per start: all layers on the GPU, flash attention, an 8-bit KV cache, `--jinja` for the
   model's own tool template, thinking off by default, one slot; a MoE model that does not fit
   keeps some experts on the CPU (`--n-cpu-moe`). It sits in the kill-on-close Job Object. The user
   may instead connect any OpenAI-compatible server (LM Studio, Ollama, vLLM): plain HTTP only to
   the loopback address.
4. **The on-device assistant needs no licence feature** (amends J4 for this case only: the model
   runs on the user's hardware). The MCP connector is free too since
   ADR-0068; cloud providers keep the `assistant` flag.
   Recorded as an assumption in `docs/00-open-questions.md` until the owner confirms.
5. **Same tools as the MCP connector.** The loop (`stokes/llm/agent.py`) offers the five MCP tools
   (search, describe, run, events, wait), with a cheat-sheet of the common commands and their
   required parameters in the system prompt, results clipped to 6,000 characters, and tool output
   treated as data. Commands run where every command runs (the geometry store's hand-off to the
   server's event loop); the model call and `stokes_wait` run on the assistant's thread.
6. **Agent-shaped API** (three rounds):
   - Round 1: `geometry.faces` (every face's centroid, normal and area, filtered and paged);
     reciprocal partners on paired boundaries; `project.open recover`; `run.status` before any run
     is `state: "none"`; reuse said in words.
   - Round 2: `project.digest` (the case in one trimmed reply); `stokes_wait` (one call until a
     job ends); `view.show` (a saved or partial results view applied in every open window, merged
     over the one on screen).
   - Round 3: close matches instead of the full list for an unknown command, verb synonyms
     (`mesh.run` → `mesh.generate`), "did you mean" for an unknown parameter; `assistant.undo`
     takes back every change of the last answer; the app autosaves when a mesh, a run or an answer
     ends.
7. **Every change an assistant makes is an ordinary command**: journaled, undoable, and shown in
   the chat as it happens.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Ollama or LM Studio as the bundled runtime | Both are larger installs with their own model stores and update cycles; `llama-server` is one pinned archive Stokes controls. Both stay supported through "use my own server". |
| vLLM | No native Windows; much larger. |
| All commands as tools | Two hundred tool schemas fill a small model's context and lower its accuracy; five tools plus a cheat-sheet measured better in the MCP connector. |
| A hub search instead of a catalogue | Unpinned files, unknown licences and tool-call quality; a drop-down needs a short, checked list. |
| 4-bit KV cache for more context | Tool-call accuracy drops; 8-bit halves the memory of f16 without it. |

## Consequences

- A user with an 8 GB NVIDIA GPU can drive Stokes in words with no account and no data leaving
  the computer. The first use downloads about 0.8 GB of runtime and 3-21 GB of model.
- Linux and non-NVIDIA computers use their own server until a Vulkan/Linux runtime build is added
  to the catalogue.
- The catalogue's pins must be refreshed when better small models appear. **The Stokes-task
  benchmark exists** (`stokes/llm/bench.py`, `tools/bench_assistant.py`): eight tasks (materials,
  parameters with units and expressions, display units, a region, an undo), each in a fresh project,
  judged by the project afterwards; it ranks models by tasks passed, failed calls and time. It has
  not yet been run on real models (downloads await approval); its result decides the default.
- Not yet measured on this project: tokens per second per model on the reference GPU; the panel
  reports llama.cpp's own figure after each answer.

## Addendum (2026-12-14): measured on Stokes tasks, and the harness hardened from the failures

With approval, the four catalogue models and llama.cpp b13171 were downloaded (each checked
against its pinned SHA-256) and run on the reference workstation (NVIDIA RTX 4000 Ada, 20 GB).

**Speed** (`llama-bench`, Qwen 3.5 4B Q4_K_M): generation 86-88 tok/s with flash attention, the
same with an 8-bit KV cache; prompt reading 6,439 tok/s with f16 against 5,032 with q8_0. An
agent re-reads long prompts each turn, so the runtime now keeps the f16 cache when the GPU has
2 GB to spare and uses q8_0 only when memory is tight (decision 3 amended).

**Accuracy, iterated.** `stokes.llm.bench` runs 13 tasks in fresh projects (materials, parameters
with units and expressions, display units, regions, a rename, an undo, a library fluid, and
setting inlet, outlet and walls on a duct's faces) and judges the project afterwards; a failed
task whose answer reads as success counts as a false claim. The 4B started at 7 of 11 tasks with
24 failed calls. Each round read the traces and fixed the cause:

| Round | Cause seen in the traces | Fix |
|---|---|---|
| 1 | the same search nine times; `project.new` called when lost; answers over failed calls | `stokes.llm.guard`: refuse a third identical call, refuse project-replacing commands not asked for, one correction before accepting an answer with a command still failed; ranked search returning `call` signatures; cheat-sheet with `parameter.define`, `material.create`, `region.create`, `node.rename`, `history.undo` |
| 2 | refusals answered by the same call again; node names where paths are wanted | after three refusals the model answers with no tools; "no node 'x'; did you mean <path>" |
| 3 | units in `dimension`, `{U_in}` in expressions, `template: air`, a path as a new name, Cantera for plain air | dimension inferred from a unit; a hint for braces; template aliases; `node.rename` keeps the last part; the Cantera error points at the built-in air |
| 4 | a part named by name; a lone member or string where a list belongs; `duct-sides`; endless searching | part names resolve; `repair` wraps lone values from the command's schema and cleans names; a hint after four searches; the faces-to-boundary recipe in the prompt; 24 steps as in the app |
| 5-6 | a bare member as `target`; `velocity-inlet` / `velocityInlet`; "does not use p"; the wrong end of the duct | `boundary.assign` wraps one member; kinds normalised; the error lists what the kind uses; `geometry.faces` gives each face `at` (`x_min` ...) |

**Final result, two runs each:** every model passed all 13 tasks in both runs with no false
claims. Qwen 3.6 35B-A3B made no failed call (75 s, 45-49 tok/s with some experts on the CPU);
Qwen 3.5 9B three (76-83 s, 52 tok/s); Qwen 3.5 4B three to seven (49-61 s, 75 tok/s); the 9B
8-bit four to five and slower (34 tok/s), so it is kept for comparison only. `best_fit` now
suggests the 35B-A3B from 16 GB, the 9B from 8 GB and the 4B below. A live check in the app with
the 35B (a parameter, a library material and a region using it) took four calls, none failed,
and the project matched the answer.

**Limits.** 13 tasks are a small sample of set-up work, and none meshes or runs a solver; the
results hold for this GPU and these builds. Add tasks to `stokes.llm.bench.TASKS` as agents meet
new failure modes, and re-run `tools/bench_assistant.py` when the catalogue changes.
