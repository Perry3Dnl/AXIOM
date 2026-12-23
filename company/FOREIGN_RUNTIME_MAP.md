# Remaining foreign company runtime

Reviewed source snapshot: `49d452deee44b16f2fcc5f4ae8135bf6209d7915` (source-only host-manager
snapshot, unpacked with `tar --no-same-owner`). Line counts below were measured in that snapshot:
`.github/workflows/company.yml` 248, `deploy/company/README.md` 54, `company.sh` 1565,
`worker.sh` 787, `chat-worker.sh` 255, `openai-worker.sh` 149, `cursor-worker.sh` 95,
`test-openai.sh` 44, `test-openai-rate.sh` 23, `test-chat.sh` 116, `test-scheduler.sh` 159,
`test-verification.sh` 82, `test-recovery.sh` 55, `test-publish.sh` 42, `test-batch.sh` 41,
`test-activity.sh` 28, `test-cursor.sh` 19, `test-cursor-smoke.sh` 27.
HTML/CSS in `company/exco.axc` is an output contract, not a foreign implementation.

Earlier map citations (W-0090) were taken against `2644a1632319ce8ea53deb61254d66d73aeb9280`;
that tree was 18 lines shorter in `company.sh` and 12 shorter in `openai-worker.sh`, so every
line number below is re-cited against `49d452` from the unpacked files.

## W-0281 implemented layer: `openai-worker.sh` (snapshot lines 1-149)

Native replacement module: `company/modules/exonoms/openai_plan.axc` (identity
`86a8064b163b1f018e9e362ba46d1fed49f62217fa8a6bc6f0ca0421ccdb45e1`). Parity vectors:
`company/tests/openai_plan_test.axc`, whose expected values come from the host script lines below
and from `deploy/company/test-openai.sh` (lines 16-41: payload shape, tight cap 6926, quota and
transport handling, max output 8192, ledger cents 1/0/10/34) and
`deploy/company/test-openai-rate.sh` (lines 12-23: `Retry-After: 3` -> wait 4 and throttle 3,
`Retry-After: 90` -> stop after 1 call, quota does not throttle).

Behavior mapped from `deploy/company/openai-worker.sh`:
- line 14: `openai_key_ok` - key is nonempty and contains no LF or CR.
- lines 22-26: `openai_rate_delay` - awk `IGNORECASE=1 tolower($1)=="retry-after:"`, strip every
  CR from `$2`, keep the last numeric `$2`; if it is 1-6 digits print its base-10 value, else 60.
- lines 35-41: `openai_retry_stop` (only HTTP 429 without quota/billing code retries),
  `openai_retryable` (attempt 2 or delay > 60 stops), `openai_wait_after` (`delay > 0 ? delay+1 : 2`).
- lines 45-49: `openai_detail_for` - `.error | (.code // .type)` first line, kept only if
  `^[A-Za-z0-9_.-]{1,40}$`; detail is `HTTP <code>[ <token>]`.
- line 53: `openai_cap_ok` - `^[0-9]{1,6}$`; line 54: `openai_limit_for` - `cap * 10000000`.
- line 60: `openai_rounds` - `20 + cap/10` clamped to 30..60.
- line 65: `openai_min_ok` - `used + 2048*10000 <= limit`.
- lines 87-96: input-token guard (`>=0, <=250000`, integer -> N), `input_worst=(tokens+2048)*5000`,
  `output_cap=(limit-used-input_worst)/10000` (bash truncation), break below 2048, cap at 8192,
  `worst=input_worst+cap*10000`, break when `used+worst > limit`.
- lines 82-85 and 101-111: HTTP issue classification and debit refund rules for authentication
  (401/403), configuration (400/404/422 with object error), credits (429 quota/billing code),
  rate_limit, api_error and transport; a non-200 other than 401/403/422/429 is an api_error and
  stays debited, while 429 always refunds `used=$prior`.
- lines 114-117: usage validation and debit `(input-cached)*5000 + cached*100 + output*10000`
  bounded by `openai_worst`; input <= 252048, output <= cap, cached <= input.
- lines 119-121: `reported_tokens` adds `input_tokens + output_tokens` only for `^[0-9]{1,9}$`
  (<= 999999999).
- lines 143-147: ledger text is `^[0-9]{1,15}$` and spent cents is `(n + 9999999) / 10000000`.

Missing native capabilities that keep the host-side wrapper (not replaced by this pure module):
- no verified native HTTP/TLS or Unix-socket client in this base commit for the Responses API,
  the root-owned gateway socket or `curl --proto '=https' --max-filesize`;
- no native JSON parser/serializer for the request body, `.usage`, `.output` and `.error`
  objects (jq -er failure semantics; W-0091 learned jq -0 must be canonicalized to 0);
- no native process effects for `sleep`, `date`, `SECONDS`, `provider_throttle` and the root-owned
  scratch ledger/rate directories with atomic writes and 30-day retention;
- `sandbox_tool()` stays an explicit trusted-host boundary: model commands never execute on the
  host, and the worker never sees the API key; auth headers and the provider key remain on the
  host side and are not represented in this module.

Not yet covered from `openai-worker.sh`: payload construction/request writing (lines 60-80, 98-100),
output-array interpretation and `sandbox_tool` handoff (lines 124-141), and the file/gateway
transport itself. These are listed as follow-up work below.

## Other foreign layers (re-cited against 49d452)

`deploy/company/company.sh` (1565 lines, root-owned manager and subcommand dispatch inside
`unpack()` at line 765):
- wrapper and social contract: `as_worker` 42-46, `contained` 47-64, `deploy_wait` 65-70,
  `exco_read` 71-80, `exco_as` 81-103, `exco_batch` 104-118, `secret` 119-120.
- providers and budgets: `provider_retry` 122-133, `budget_room` 134-143, `chat_secret_name` 144,
  `has_key`/`key_state` 148-155, `key_check` 156-177, `provider_ready` 198-212,
  `provider_capacity` 213-224, `select_provider` 264-319.
- verification/recovery/preflight: `verification_link` 322-324, `verification_scan` 356-388,
  `requirements_check` 410-445, `source_archive` 465-479, `preflight` 507-521,
  `verification_apply` 522-541, `recovery_scan` 542-582, `recovery_apply` 583-623.
- dashboard/web: `provider_costs` 624-633, `provider_snapshot` 649-679, `activity_snapshot`
  686-743, `render` 752-763, `inbox` branch 964-993, `activity` branch 992-994; install creates
  `$web/inbox` 0730 owned by the web user (lines 824-827) and the timers/services at 824-903
  (housekeeping timer 15 s, activity timer 10 s, publish timer 5 min, inbox path unit).
- scheduler: `housekeeping` branch 995-1141 (tidy, key checks 1000, verification/recovery scans
  1001-1002, `exco next` gate 1013, provider selection 1089, `systemd-run` worker launch 1100,
  retention cleanup 1119-1121, launch-why/scheduler view 1126-1139).
- long-running host paths: `cursor-image` 1142-1194, `gateway` 1275-1328 (Caddy container keeping
  `ANTHROPIC_API_KEY` outside the worker, Unix socket 1309-1327), `image` 1329+, `render` 1537,
  `gate` 1540, `status` 1543, `export` 1557.
- `deploy/company/worker.sh` (787 lines): task preparation and result intake 195-430, wrapping at
  259-302, tool container 522-523, worker container 568-569 with `--network=none --cap-drop=ALL
  --security-opt=no-new-privileges`, gateway socket forward via socat 576, result.txt parsing
  668-695, completion/review handoff 731-783; publishing/merging remains in worker.sh (comment
  line 660; not re-audited for this item).
- `deploy/company/chat-worker.sh` (255 lines): provider table and prices 11-53, model file 54,
  `chat_http` 59-73, `chat_key_check` 74-112, `chat_detail_for`/estimate 113-122,
  `chat_issue_for` 123-140, `chat_run` 141-249, `chat_spent_cents` 250-255.
- `deploy/company/cursor-worker.sh` (95 lines): identity status 7-16, `cursor_query` 17-59 with
  container isolation flags 24-27, `cursor_run` 60-95.
- `.github/workflows/company.yml` (248 lines): CI shell checks and host test scripts line 58,
  deploy/install path 153-216, host source packing 177.
- Tests kept as host parity fixtures until each layer is replaced: `test-openai.sh` 44,
  `test-openai-rate.sh` 23, `test-chat.sh` 116, `test-scheduler.sh` 159,
  `test-verification.sh` 82, `test-recovery.sh` 55, `test-publish.sh` 42, `test-batch.sh` 41,
  `test-activity.sh` 28, `test-cursor.sh` 19, `test-cursor-smoke.sh` 27; `README.md` 54.

## Dependency-aware follow-up work for the remaining host components

Filed as an ordered list so later items can depend on earlier ones; no host source is removed
until the replacement is verified and integrated.
1. openai-worker.sh host wrapper (lines 1-149 outside openai_plan.axc): native request/response
   adapter, JSON codec, ledger/rate files and sandbox_tool handoff. Depends on verified
   `openai_plan.axc` and on native HTTP/JSON capabilities.
2. chat-worker.sh (255 lines) and its 8-provider pricing/model tables. Depends on the same
   HTTP/JSON/secret boundary as item 1.
3. cursor-worker.sh (95 lines) container invocation and identity status. Depends on the native
   sandbox/container boundary and item 1's secret boundary.
4. worker.sh driver (787 lines: prompt/task assembly, tool container, result parsing, publish and
   merge). Depends on items 1-3 and on native filesystem/git boundaries.
5. company.sh scheduler and housekeeping (lines 765-1560 and helpers 42-763): gate, provider
   selection, verification/recovery scans, budgets, timers. Depends on items 1-4 and on the
   native company record module.
6. company.sh dashboard/inbox/gateway/image (activity_snapshot 686-743, render 752-763, inbox
   964-993, gateway 1275-1328, cursor-image 1142-1194). Depends on item 5 and on native process
   and systemd interfaces; HTML/CSS stays an output contract.
7. install/secrets/deploy workflow (.github/workflows/company.yml 153-216, company.sh 824-903):
   last, after replacements run locally; requires owner-approved deployment authority.
