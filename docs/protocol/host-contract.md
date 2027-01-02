# The Stokes host contract

What a machine must provide for Stokes to mesh and solve on it over SSH (ADR-0062). Written from
the code as it is on 2026-12-20; each statement names the module that makes it true. Anything not
implemented is marked **Planned**. Where this page and the code differ, the code is right and
this page needs fixing.

A host that meets sections 1 to 7 works however it was set up: by hand or
by a service. The numbers here (limits, timeouts) are the code's
constants and are a draft until a second person has checked them against it.

## 1. The record on the client

A host is one entry in `$STOKES_HOME/hosts.json` (`stokes/run/ssh_hosts.py`, `SshHost`), added
with `host.add`:

| Field | Meaning | Checked by |
|---|---|---|
| `name` | Short name in the app; lower-case letters, digits, `_`, `-`, 1 to 64, not `local` | `check_name` |
| `host` | Address or DNS name; letters, digits, `.`, `_`, `-` | `check_host` |
| `user` | The login account | `check_host(field="user")` |
| `port` | SSH port, default 22 | `host.add` |
| `key` | Path to a private key file on the client, or empty | `check_key` |
| `python` | The interpreter to run on the host, default `python3`; only `[A-Za-z0-9._/+-]`, not starting with `-` | `check_python` |

The file holds no password, key material or secret.

## 2. SSH

The host runs an SSH server that:

1. **Accepts key login for `user`** without a prompt. Every call is made with `BatchMode=yes` and
   `IdentitiesOnly=yes` (`strict_options`), so a password or passphrase prompt is a failure.
2. **Has an `ed25519` host key.** `host.fingerprint` and `host.trust` scan with
   `ssh-keyscan -t ed25519` (`stokes/run/ssh.py`, `_scan_keys`); a host with only RSA or ECDSA
   keys cannot be trusted through the app.
3. **Allows local port forwarding** to its own loopback (`Tunnel`: `ssh -N -L`), and a login shell
   that is POSIX: the client runs `cat`, `kill -0`, `mkdir -p`, `nohup` and `sh -c` there
   (`remote_session`, `remote_alive`, `start_agent`).

How the client verifies the host, as implemented:

- `-F none` first: no SSH configuration file is read (`ssh_options`).
- `StrictHostKeyChecking=yes` against Stokes' own `$STOKES_HOME/known_hosts`; the system file is
  not consulted (`GlobalKnownHostsFile` is the null device). Never `accept-new`.
- `ProxyCommand=none`, `ProxyJump=none`, `ControlMaster=no`, `ForwardAgent=no`, `CheckHostIP=no`.
  A jump host is not supported.
- A key is added only by `host.trust(host, fingerprint)`: one scan, the fingerprint of the scanned
  line compared with the one the person gave, and that same line written (`trust_host`). An unknown
  key is `host.key_unknown`; a different key from the one on file is `host.key_changed` and needs
  `replace`; a fingerprint that does not match the scan is `host.fingerprint_mismatch`.
- **A person confirms the fingerprint.** It comes from whoever runs the machine, not from
  `host.fingerprint`'s own answer (ADR-0062 decision 7).

Set-up commands (`stokes/api/commands/host_setup.py`), none of which trusts a host:

- `host.keygen` makes one ed25519 pair in `$STOKES_HOME/ssh/` if there is none
  (`stokes/run/ssh_keys.py`): no passphrase, comment `stokes-host-key`, private key kept to its
  owner. It returns `public_key` (the line for `~/.ssh/authorized_keys` on the host),
  `fingerprint`, and `key` (the private key's path, for `host.add`). The private key is never
  returned.
- `host.check` reports which parts of this contract a host meets (section 8).

## 3. The agent on the host

### 3.1 The package

- `python` on the host can `import stokes_agent` (`check_agent_importable` asks before anything is
  started; failure is `host.agent_not_installed` with the two ways to fix it). The agent imports
  `stokes.errors` and `stokes.log`, so the `stokes` package must be importable too: the wheel is
  `stokes-cfd` with the extra `agent` (`msgpack`), and `extract` (`vtk`) for results.
- **Python 3.13 or later** (`pyproject.toml`, `requires-python`). The agent does not check its own
  interpreter; it has been seen serving on 3.12 from a source checkout, which is not supported.
- `msgpack` is required before the agent announces itself (`__main__._require_wire_codec`).
- Agent version: `stokes_agent.__version__` (`0.0.1.dev0` today). Protocol version:
  `stokes_agent.protocol.PROTOCOL_VERSION = 3`.

### 3.2 The state directory

Always `~/.stokes/agent` of the login account: the client reads `"$HOME"/.stokes/agent/...`,
expanded by the host's shell (`stokes/run/ssh.py`, `remote_state_path`), whatever
`STOKES_AGENT_HOME` is on the host.

| File | Content | Written by |
|---|---|---|
| `session.json` | `{pid, port, started, protocol, supervised}`; no secret | `daemon.write_session`, atomically |
| `secret` | 32 random bytes as hex; mode 0600, folder narrowed to its owner | `daemon.write_secret` |
| `agent.log` | stdout and stderr of an agent the client launched | the launch command |

A secret file readable by group or other is treated as exposed: the agent discards it and makes a
new one at its next start (`daemon.read_secret`). Jobs live in `$STOKES_AGENT_HOME/jobs`, else
`~/.stokes/jobs` (`jobs.default_root`), one folder per job id `j_<12 hex>`.

### 3.3 How the agent is found or started

`SshRunner._attach` (`stokes/run/ssh_runner.py`), on the first call to a host:

1. Read `session.json` (`remote_session`).
2. **Attach** when it names a pid that `kill -0` finds alive (`running_agent`), whoever started
   that agent. A record whose `protocol` is not 3 is refused with `host.agent_protocol`; nothing
   is started.
3. Otherwise **launch**: `nohup <python> -m stokes_agent --serve --state-dir "$HOME"/.stokes/agent`
   in the background, then poll for a new `session.json` for up to 60 s (`start_agent`;
   `host.agent_missing` on timeout). This agent detaches and exits after twelve hours with no
   client and no running job (`daemon.IDLE_EXIT_S`).
4. Read `secret` over SSH (`read_secret`; held in memory, never written on the client), open the
   tunnel, and complete the handshake (section 4).
5. If the recorded port does not begin the handshake at all (`NoAgentAnswered`), launch as in 3.
   A peer that answers the handshake and fails it is an error and nothing is launched.

Closing the app closes the tunnel, not the agent (`SshRunner.close`).

### 3.4 A supervised agent

`stokes-agent --serve --state-dir ~/.stokes/agent --no-idle-exit` (`__main__._serve_detached`
with `supervised=True`): stays in the foreground, has no idle exit, records `supervised: true`,
stops its jobs and exits 0 on SIGTERM, and removes its own `session.json` on a clean stop.
`--no-idle-exit` needs `--state-dir` and cannot be combined with `--idle-exit`.

It must run **as the login account, with that account's `~/.stokes/agent`**: the client checks the
pid as that account and reads the secret as that account. A restart interrupts running jobs: the next agent
marks them `interrupted` (`JobStore.recover`); jobs are not re-adopted.

## 4. The handshake

Over the tunnel, to the agent's loopback port (the agent binds loopback only; `AgentServer`
refuses any other address). Frames are a 4-byte big-endian length and a msgpack map, at most
64 MiB (`protocol.MAX_FRAME`).

```
client -> agent   hello {protocol: 3, nonce: nonce_c, client}
agent  -> client  hello {protocol: 3, nonce: nonce_a, proof: HMAC-SHA256(secret, "agent"  + nonce_c + nonce_a)}
client -> agent   hello {protocol: 3, proof: HMAC-SHA256(secret, "client" + nonce_a + nonce_c)}
agent  -> client  hello {protocol: 3, proof, agent: "stokes-agent/<version>"}
```

- The client checks the agent's proof before sending its own (`AgentClient.connect_mutual`); both
  sides compare in constant time (`handshake.check_proof`).
- An agent started with `--state-dir` is in **serve mode** and accepts nothing else: a protocol-2
  token hello is answered `protocol 3 expected`, every other refusal is the one message
  `handshake rejected` (`handshake.accepts`, `refusal_for`). The mode is fixed when the agent
  starts and cannot be chosen by a client.
- The secret never appears in an argument, in `session.json`, on stdout or in a log.

## 5. What the agent reports

### 5.1 `agent.info`

`AgentServer._agent_info`. Cheap; a client calls it first.

| Key | Value |
|---|---|
| `agent` | `"stokes-agent/<version>"` |
| `version` | `stokes_agent.__version__` |
| `protocol` | `3` |
| `python` | the agent's Python version, e.g. `"3.13.2"` |
| `methods` | every method name this agent has, sorted |
| `jobs_root` | where jobs live on the host |
| `supervised` | whether it was started with `--no-idle-exit` |
| `idle_exit` | seconds of idleness before it exits, or null for never |
| `started` | when the agent started, seconds since the epoch |

`version`, `python`, `supervised`, `idle_exit` and `started` are new with ADR-0062; an older
agent answers without them, and a client must read each as possibly absent.

With `solvers: true` it adds `solvers` (`stokes_agent/solvers.py`), which sources the default
install's environment once and so can take seconds the first time:

```
{"openfoam": {"install": "e_<12 hex>", "project": "OpenFOAM", "version": "14",
              "flavour": "org", "supported": true} | null,
 "why": "",                       # why there is no usable OpenFOAM, when openfoam is null
 "programs": {"gpuSimpleFoam":         {"path": str | null, "version": str | null},
              "gpuPimpleFoam":         {...}, "gpuFluidFoam": {...}, "gpuVoFFoam": {...},
              "coupledSimpleFoam":     {...}, "coupledSimpleFoamAmgX": {...}}}
```

`path` is where the program is on the install's own `PATH` (null when absent). `version` is the
first line of `<program>.version` beside the executable, when that file exists and is one plain
token (a commit id, a tag); otherwise null. Nothing is executed to find either. An agent older
than ADR-0062 refuses the `solvers` parameter (`bad parameters`).

### 5.2 `host.probe`

`engine_env.host_record`, wrapped by the app as `{host, available, why, record}`
(`HostRegistry.probe`). The record:

```
{"hostname", "system", "release", "machine", "python", "cpu_count", "memory_bytes", "home",
 "gpus": [{"name", "memory_bytes", "compute_capability", "driver"}, ...],
 "tools": {name: path | null}, "openfoam_candidates": [...], "wsl_distros": [...],
 "vtk": str | null, "agent": "stokes-agent/<version>",
 "installs": [{"id": "e_...", "bashrc", "project", "version", "flavour", "supported",
               "found_by", "why", "seconds", "utilities": {name: path | null},
               "inventory": {...}, "parallel": {"available", "backend", "max_ranks"}}, ...],
 "default_install", "default_install_id": "e_..." | null, "why",
 "solver_modules": [...], "utilities": [...], "libraries": [...],
 "etc_functions": [...], "etc_case_dicts": [...], "tutorials_root": str | null}
```

- `gpus` comes from `nvidia-smi --query-gpu=name,memory.total,compute_cap,driver_version`, asked
  once per agent process, at most 16 cards, `[]` without `nvidia-smi` (`probe.gpus`).
- `default_install_id` is inside `record`. A client names an install by id, never by path
  (`resolve_engine`).
- `installs[].utilities` maps each allow-listed program (`engine_env.UTILITIES`, which includes
  `gpuSimpleFoam`, `gpuPimpleFoam`, `gpuFluidFoam` and `gpuVoFFoam`) to its path or null.

## 6. Jobs and their limits

Methods (`AgentServer.__init__`): `job.create`, `job.put`, `job.start`, `job.cancel`, `job.stop`,
`job.times`, `job.status`, `job.list`, `job.delete`, `job.read`, `job.outputs`, `job.forces`,
`job.les_check`, `job.sensitivity`, `job.export`, `job.export_cancel`, `job.export_drop`, `log.tail`,
`artifact.get`, `extract.surfaces`, `extract.fields`, `mesh.fidelity`, `mesh.cut`, `slice.cut`,
`iso.cut`, `stream.trace`, `vector.sample`, `host.probe`, `probe`, `ping`, `agent.info`,
`agent.shutdown`. `agent.info.methods` is the list a given agent really has.

| Limit | Value | Where |
|---|---|---|
| One frame | 64 MiB | `protocol.MAX_FRAME` |
| Files in one `job.create` | 32 MiB in total | `server.MAX_CREATE_BYTES` |
| One `job.put` chunk | 8 MiB | `server.MAX_PUT_BYTES` |
| One staged file | half of what one job may hold, at least 512 MiB; or `STOKES_AGENT_MAX_FILE_BYTES` | `jobs.max_file_bytes` |
| **One job's folder, as staged** | **half of the free disk beyond the reserve, at least 1 GiB, at most 64 GiB; or `STOKES_AGENT_MAX_JOB_BYTES`** | `jobs.max_job_bytes` |
| What a job copies from another (`copy_from`) | as one job's folder, at least 2 GiB | `jobs.max_copy_bytes` |
| Free disk that must remain after a write | 1 GiB | `jobs.DISK_RESERVE_BYTES` |
| Steps in one job | 32 | `JobStore._check_steps` |
| A step's log | looked at every 64 MiB (a flooding one is stopped); 512 MiB at most | `jobs.MAX_LOG_BYTES`, `MAX_HEALTHY_LOG_BYTES` |
| A mesh relayed from another host | the solving host's limit for one job, at most 4 GiB unpacked | `stokes/run/mesh_relay.py`, `MOST_RELAYED_BYTES` |

- A step's program must be on the agent's allow-list (`jobs.ALLOWED_UTILITIES`) and present on the
  install; its arguments are checked (`flags.py`). Paths are relative, inside the job folder.
- A job never outlives the agent that started it. States: `queued`, `running`, `cancelling`,
  `done`, `failed`, `cancelled`, `interrupted`.
- While a client is connected the agent sends a `heartbeat` event every 5 s
  (`server.HEARTBEAT_INTERVAL_S`).
- **One GPU per job, not enforced.** A GPU program is one process on one card. The agent does not
  choose a device and does not stop two jobs sharing a card. **Planned (M5):** a per-GPU lock and
  a resumable upload.

## 7. What the solvers need

The agent drives these as separate programs; none of it is part of Stokes.

| Need | Detail | How the agent finds it |
|---|---|---|
| OpenFOAM Foundation 14 | Another version or the ESI flavour is listed as unsupported | `engine_env.bashrc_candidates`, `STOKES_OPENFOAM_BASHRC`; `supports` |
| The GPU programs | `gpuSimpleFoam` (engine `gpu.simple`), `gpuPimpleFoam` (`gpu.pimple`), built from the public gpuSimpleFoam repository with `./Allwmake` into the user tree (`FOAM_USER_APPBIN`), with `libgpuSimple` and `libgpuAMGSolvers` in `FOAM_USER_LIBBIN` | on the install's captured `PATH` (`resolve_utility`) |
| AmgX 2.5 | `libamgxsh.so` where the programs' rpath or `LD_LIBRARY_PATH` finds it | not probed |
| The coupled solver | `coupledSimpleFoam`, and `coupledSimpleFoamAmgX` for `coupled.gpu` | on the captured `PATH` |
| An NVIDIA driver | `nvidia-smi` on `PATH`; CUDA 12 runtime for the programs | `probe.gpus`; the runtime is not probed |
| A card the programs were built for | The compute capability must be in the build's list | **not checked on the host**; the cost model checks its own list (`cost_model.json`, `gpu_architectures`) |
| VTK | For results (`extract.*`, slices, traces); without it meshing and solving still work | `engine_env.vtk_version` |

Known gaps:

- **The architecture lists disagree** (ADR-0062, Risks): the image recipe, the cost model and the
  solver's own default each name a different set. A host's programs may not run on its card even
  when the estimate says they will, and the other way round. **Planned (M3):** one list.
- `gpuFluidFoam` and `gpuVoFFoam` are known to the agent (probe, allow-list, no arguments) and
  reported by `agent.info`. The engines `gpu.fluid` and `gpu.vof` write cases for them (ADR-0062,
  M4 addendum), and `host.check` lists a host as having those engines when the programs are
  there; a host without them is still ready for the others. **Each engine's case has been run once, on a WSL host, never over SSH**, and the two programs are open changes in the solver repository, not its default
  branch: a host built from that branch has neither.
- `gpuSpeciesFoam` and `gpuAdjointFoam` (ADR-0062, M4b addendum) are known the same way and
  written for by `gpu.species` and `gpu.adjoint`; each case has been run once on a WSL host, never
  over SSH, and both programs are open changes in the solver repository.
- The `<program>.version` files are written by the image recipe (unbuilt) and by nothing else; a
  hand-built host reports `version: null` until someone writes them.
- On native Windows the GPU programs come from FoamWin's `bin/amgx` (`native_env.py`); a remote
  SSH host is POSIX, so that path is not part of this contract.

## 8. Checking a host

`host.check(host, connect=true)` (`stokes/run/host_check.py`) walks this contract and returns:

| Key | Meaning |
|---|---|
| `ready` | an agent answered and reports a supported OpenFOAM |
| `gpu_ready` | `ready`, at least one GPU, and `gpuSimpleFoam` present |
| `checks` | every step, in order, each `{id, status, detail, fix}` |
| `missing` | the steps whose status is `missing` or `action`, each with its fix |
| `trusted`, `fingerprint`, `confirm` | the host key: whether the one presented is on file, its SHA256, and how a person confirms it |
| `agent` | `running`, `pid`, `supervised`, `protocol`, and from `agent.info` the versions and `idle_exit` |
| `attached` | whether the agent was already running when this client connected (`SshRunner.attached`); null when it was not contacted |
| `solvers`, `engines`, `gpus` | `agent.info`'s solver report, the engines whose program is present, the probe's cards |

Steps, in order: `ssh_client`, `identity`, `reachable`, `host_key`, `login`, `agent`,
`agent_package`, `agent_info`, `openfoam`, `gpu_programs`, `gpu`. A status is `ok`, `missing`
(something to fix), `action` (something a person must do or decide), `info`, or `skipped` (an
earlier step stopped the walk).

- The SSH part stops at the first failure. Nothing is sent to a host whose key is not the one on
  file; an untrusted key is `action` with the fingerprint, a different key is `missing`.
- **The check never writes `known_hosts`.** The fingerprint in the reply is for a person to
  compare with what the machine's owner gives, before `host.trust`.
- With no agent running, `connect: true` starts one, as any first call to a host does. A running
  agent counts even when the record's `python` cannot import the package.
- It is not checked whether the GPU programs were built for the card's compute capability.
- What a check found is kept for the session (`HostRegistry.checked`); it is not stored.

By hand, without the app:

```bash
ssh -i <key> -p <port> <user>@<host> 'python3 -m stokes_agent --host' | python3 -m json.tool
```

prints the `host.probe` record without starting an agent.
