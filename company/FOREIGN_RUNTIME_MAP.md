# Remaining foreign company runtime (W-0090)

Pinned host-manager snapshot: `2644a1632319ce8ea53deb61254d66d73aeb9280` (extract `/work/host-src`).
This item does not implement replacements. HTML/CSS in `company/exco.axc` is an output contract, not a foreign implementation.

Verified against the extracted snapshot (`/work/host-src`) in this session: `README.md` (all 54 lines); `company.sh` lines 1-20, 482-541, 542-570, 580-670, 679-784, 898-965, 785-790; `chat-worker.sh` lines 1-80 and call sites (`chat_http` 41-49, `chat_key_check` 54-69, `chat_run` 92-170); `cursor-worker.sh` (all 84 lines); `worker.sh` key lines (result handling, session limits, publish); `openai-worker.sh` `openai_http` call sites; `.github/workflows/company.yml` lines 1-40, 125-140, 145-190, 190-231; `company/exco.axc` line 744 (file has 853 lines). Prior session C-0285 inspected `worker.sh` (full), `openai-worker.sh` (`openai_http`), `company/exco.axc` dashboard, `company/README.md`, `docs/AI_GUIDE.md` IO. `src/SymbiosisAgents.Web/Company.cs` is named in `company.yml` line 24 but is not in the snapshot (the tarball holds only `deploy/company/*` and `.github/workflows/company.yml`).

## Already native

- Records, launch gate, work loop, owner dashboard HTML: `company/exco.axc` (`cmd_dashboard`). `company/README.md` lines 24-27 state that the live company runs on the EXONOMS server, not in this folder, driven through GitHub Actions and the website repository's company workflow.
- Shared AXIOM IO: `@File`/`>File`/`@Dir`/`@In`/`>Out`/`@Rnd`, `dhmp_request` (`@Net`, allowed hosts only), `run_process` (`@Proc`), `program_args` (`@Env`) in `docs/AI_GUIDE.md`.
- `exco tidy` / `exco next` already run inside the host sandbox (`README.md` Execution).

## Foreign layers (inspected host source)

### 1. Worker and container orchestration

Host: `deploy/company/worker.sh` (C-0285). Claude sessions use `podman run --network=none --cap-drop=ALL --security-opt=no-new-privileges` with CPU, memory, and pids limits, bind-mounting the Anthropic gateway socket and `/work`. API workers extract the AXIOM tree, then `sandbox_tool` runs further rootless offline containers (`--read-only`, tmpfs `/tmp`). After the session, `worker.sh` parses `/work/out/result.txt` and calls `ex complete`, `ex checkpoint`, or `ex block`.

`company.sh` `housekeeping` (lines 708-784; `exco_as manager next` at 716, `systemd-run` at 757, registration wait at 763-771): after `exco_as manager next`, it `systemd-run --unit=exonoms-company-worker-$n --property=RuntimeMaxSec=4200 "$self" worker "$item" "$family" "$n" "$sha"`, then waits until a contribution `by: worker-$family-$n` exists.

Native today: `run_process` can start a program. Missing capability: a native sandbox launcher that applies network-none, capability drop, no-new-privileges, CPU/memory/pids limits, bind mounts, and systemd unit lifetime. Until that exists, Podman/systemd isolation stays a platform interface around a native orchestrator.

### 2. Provider adapters and secret isolation

Host README table: Claude (`worker.sh` + gateway), OpenAI (`openai-worker.sh`), Cursor (`cursor-worker.sh`), Gemini/xAI/DeepSeek/Moonshot/Z.ai/Qwen/MiniMax/Mistral (`chat-worker.sh`). Secrets live in root-only `/etc/exonoms-company/secrets.env`. Workflow copies repository secrets on each run (`company.yml` lines 167-182); owner password is sent only as SHA-256.

- OpenAI: `openai-worker.sh` `openai_http` reads `secret OPENAI_API_KEY` and `curl --proto '=https'` to `https://api.openai.com/v1/`; the key stays in the trusted process and curl stdin (C-0285).
- Chat: `chat-worker.sh` `chat_http` (lines 41-49) same pattern: `secret "$chat_secret"`, `Authorization: Bearer` on curl stdin, `curl --proto '=https'` to `$chat_url/chat/completions`. `chat_key_check` lists `/models`. `chat_run` is a JSON tool loop (up to 24 requests) that calls `sandbox_tool` for shell commands.
- Cursor: `cursor-worker.sh` `cursor_query` (lines 17-34) reads `secret CURSOR_API_KEY` and runs `docker run` of `exonoms-company-cursor:v1` as user 65534 with `--network=bridge --cap-drop=ALL --security-opt=no-new-privileges --read-only`, passing the key only as container env; CLI permissions deny Shell/Read/Write/WebFetch/Mcp. `cursor_run` (lines 60-84) is an 18-request JSON command/done loop; model commands go to `sandbox_tool`. Image build is `company.sh` `cursor-image` (docker `exonoms-company-cursor:v1`).
- Claude: `company.sh` `gateway` (lines 901-954) runs root Docker Caddy 2.10 binding `unix//run/gw/anthropic.sock`, reverse-proxying `https://api.anthropic.com` and injecting `x-api-key` from `ANTHROPIC_API_KEY`. Workers reach it only through that Unix socket. `worker.sh` uses `socat TCP-LISTEN:8080` inside the container (C-0285).

Native today: `dhmp_request` is DHMP to allowed hosts, not general HTTPS. Missing capabilities: HTTPS client with host allow-list; secret read that never enters the worker environment; Unix-socket gateway bridge; JSON request/response for provider APIs.

### 3. GitHub publish

`worker.sh` (after the session, C-0285) loads `secret GITHUB_TOKEN`, then a short publisher container clones `Perry3Dnl/AXIOM`, applies the patch, pushes, and `curl`s `https://api.github.com/repos/Perry3Dnl/AXIOM/pulls`. `company.yml` line 13 names `COMPANY_GITHUB_TOKEN` as never inside a worker.

Missing capabilities: same HTTPS and secret isolation as adapters, plus git operations under a declared authority.

### 4. Dashboard serving, live updates, HTTP and owner auth

Native: `exco dashboard` writes a no-script HTML page (`company/exco.axc` line 744, confirmed by `grep -n` on the 853-line file at base 9b5b6443; CSS names `#company-live-title`).

Host render: `company.sh` `render` (lines 530-541) writes `$web/view/providers.tsv` and runs `exco_as owner dashboard` into `$web/view/index.html`.

Live updates: `activity_snapshot` (lines 482-529) lists `systemctl list-units` for `exonoms-company-worker-*.service`, joins `$web/view/worker-status/worker-$family-$n.tsv`, contribution heartbeats, and item title/intent, then writes `$web/view/activity.tsv`. `exonoms-company-activity.timer` refreshes every 10 seconds (`OnUnitActiveSec=10s`, lines 623-632). Housekeeping writes the last `gate.log` line to `$web/view/scheduler.txt` (lines 780-781).

Owner commands: `company.sh` comment line 11 and `inbox` (lines 679-704): the web server queues NUL-separated arguments in `$web/inbox/*.req` after the owner's login; `unpack` refuses `--by`, `--root`, `--now`. `inbox` runs `exco_as owner`, appends `$web/view/notices.txt`, then `render`. Install creates `$web/inbox` mode 0730 group 1654 (`.NET` app user, line 593-596) and `exonoms-company-inbox.path` watching `*.req`.

HTTP/auth implementation: `company.yml` lines 11-12 and 24 name `COMPANY_OWNER_PASSWORD` (dashboard login, stored only as a hash) and `src/SymbiosisAgents.Web/Company.cs`. That C# file is not in the pinned snapshot, so the login check, HTTP serve of `index.html`/`activity.tsv`, and live-page injection cannot be cited from inspected website source. README line 29 still says identities (`--by`) are stated, not authenticated, until W-0001 (line 54 is the provider key/price note).

Missing capabilities: authenticated HTTP serve of the dashboard and live TSV/HTML views; owner-command queue (host inbox is already specified); website login source still required for a full auth map.

### 5. Scheduler and housekeeping

Host README: systemd timer `exonoms-company-housekeeping.timer` runs `exco tidy` and `exco next` every 15 minutes. The README excerpt also said launch was not yet wired (`README.md` lines 13-15); inspected `company.sh` `housekeeping` (lines 708-784) now does tidy, Cursor image readiness, chat `key_check`, `verification_scan`, `recovery_scan`, `exco next`, provider select, preflight, and `systemd-run` worker launch, then 30-day cleanup of inputs, worker dirs, and status files.

`company.yml` lines 10-11: housekeeping (tidy, launch gate, API workers, dashboard) runs every 15 seconds after the previous run.

exco still runs in a disposable rootless Podman container: no network, all capabilities dropped, read-only image, 1 CPU, 512 MiB, 128 processes, 120 s (`README.md` Execution).

Native today: `exco tidy` / `exco next` are already AXIOM. Missing capability: a native timer or service loop, plus the same sandbox launcher as layer 1.

### 6. Host state, deploy, and CI driver

Host README: live records in `/var/lib/exonoms-ci/company/state` (git, user `exonoms-ci`); manager at `/usr/local/libexec/exonoms-company` (`company.sh`, root-owned). `company.yml` builds exco at `AXIOM_REF`, installs it, copies a source-only host bundle (`company.sh`, `worker.sh`, adapters, tests, README, workflow), hashes the owner password, installs secrets, starts gateway/image/cursor-image, and on push starts housekeeping. Deploy uses SSH password auth to the server (`SSHPASS` and `PreferredAuthentications=password,keyboard-interactive`, lines 149-150).

Missing capabilities: native install/deploy is out of scope for a first runtime replacement; keep CI as the reviewed deploy path until a native host manager exists.

## Named missing native capabilities (summary)

1. Sandboxed process/container launch (network, caps, cgroup limits, mounts, systemd unit lifetime).
2. HTTPS client with allow-list (provider APIs and GitHub).
3. Secret store that never exposes keys to workers.
4. Unix-socket gateway bridge for provider traffic.
5. JSON encode/decode for provider and GitHub APIs.
6. Authenticated HTTP dashboard serve and live activity feed (website `Company.cs` not in this snapshot; host already writes `index.html`, `activity.tsv`, `scheduler.txt`, `providers.tsv`, `notices.txt`).
7. Periodic scheduler/timer that invokes already-native `exco tidy`/`next` and worker launch.

Website login implementation remains uncited until a reviewed `Company.cs` snapshot is supplied.

Separate requirement (do not block W-0090 on it): a reviewed snapshot of `src/SymbiosisAgents.Web/Company.cs` from the website repository is needed to cite the login check and live-page injection; the host-manager pin `2644a1632319ce8ea53deb61254d66d73aeb9280` does not contain it.
