# Data-request approval and runtime permissions

An enquiry's approval is the permission to build, commit and push its in-scope
request code, including generated extract SQL and count-only probes. The engineer
does not need a second governance permission step. The analyst checks delivered
elements against the approval during review, before release
([#445 decision](https://github.com/nq-rdl/agent-extensions/issues/445#issuecomment-5890963065)).
Known restrictions still apply; unchecked approval is not a build blocker.

## Engineer-owned Claude Code configuration

Only the engineer may add permission rules to their settings. This catalog does
not install or edit those rules. A rule is a narrowly reviewed allowance for a
request repository, not a blanket allowlist for Git, SQL, Bash or all repositories.
Use Claude Code's [permission settings](https://code.claude.com/docs/en/permissions)
to review the actual rule syntax, precedence, settings scope and mode behaviour
for the installed version before applying anything.

Before starting an authorised build session, the engineer can review allowances
for committing generated request SQL/probes and pushing the agreed enquiry
branch. Keep the configuration local to the request repository, name the intended
Git commands and remote/branch, and review exactly which arguments the rules
match. Do not include warehouse execution, publishing releases, merging, writing
to service-desk, pushing to `main`, or bypassing hooks. Rules do not skip the
repository's PII scan, tests or other mandatory checks. Never allowlist patient
values to make a check pass.

Task authority and runtime permission are different. A commit allowance does not
authorise a triage-only session to write, nor does a probe allowance authorise a
warehouse run. Keep extract data and patient values out of commits and messages.

## Gate waivers and the human rule

A gate waiver covers a red CI check only. It is recorded in the ledger's
`gate_waivers` for one check at one head. Two gates cannot be waived:

- Missing output coverage (`release.sh outputs`, exit 13). Fix the runbook,
  data dictionary and UAT checklist instead.
- A changed execution environment after the operator run
  (`release.sh environment`, exit 12). This needs a new authorised operator run,
  or a human acceptance in `environment_acceptances`. An acceptance is not a
  waiver, and a CI waiver never accepts a changed environment.

The human rule applies to waivers and acceptances:

- `by` must be a human login. A denylist refuses known agent and bot logins.
- `ledger waivers` and `release.sh environment` read the `source` comment
  through the GitHub REST API. The comment must exist on the pull request or
  issue that the link names, its author must be the login in `by`, and its body
  must hold the decision. A waiver names the check and its head, and holds a
  form of "waive" as a whole word. An acceptance names the run commit and holds
  a form of "accept" as a whole word. The check name is a whole token.
- The link must name the deliverable pull request of the ledger entry
  (`handoff.pr`, or a `pr` in `handoff_history`) or the issue in its `ticket`.
  Any other link is refuted before any call to GitHub.
- The comment must not be created or edited after the record's `at`. Give `at`
  as a date (`YYYY-MM-DD`) or as a time with a zone (`2026-11-11T09:00:00Z`).
  A date counts to the end of that day in every time zone. A time counts from
  that time. Both allow 10 minutes for clock skew. The zone offset must be from
  -12:00 to +14:00, and `at` may not be later than now. Any other `at` is
  refuted. A review has no edit time in the API, so its submission time counts.
- The check uses `gh api` only. There is no curl fallback. An engineer needs
  an authenticated `gh` to verify a waiver or an acceptance. Without it,
  offline or after an API error, the result is "unverified", and the gate
  holds. It is never treated as verified.

Residual risk: agents post under a human account. The source check proves that
the login in `by` wrote a comment that names the decision. It cannot tell an
agent from a human. An agent must never write a waiver or acceptance comment for
the human. The check does not read negation, such as "not waive". An
acceptance comment names the run, not the environment fingerprint. With a date
in `at`, an edit up to 36 hours later can pass. A time with a zone closes this
gap. The API gives no edit time for a review body, so an edited review is not
detected. The ledger author writes `handoff.pr`, `handoff_history` and
`ticket`, so the place rule stops a source copied from another request. It does
not stop a ledger author who names another pull request there.

## If the runtime denies an action

Report the denied action and the actual reason, then stop that action. Do not
retry a denied action in another form, split or disguise the command, route it
through another agent, or disable a check. The agent must not change settings to
make the action pass. The engineer owns any separate host-configuration review;
this guidance does not promise that an allow rule overrides an auto-mode
classifier or another runtime control. No such override was tested here.

## The raw-data guard fails closed

The data-request plugin runs `hooks/data-request-guard.sh` before each Read,
Grep, Glob, Write, Edit and NotebookEdit call. For Read, Grep and Glob it denies
any call that could reach `data/00_raw/`. For Write, Edit and NotebookEdit it
denies a target path under `data/00_raw/`, with no exception
([#647](https://github.com/nq-rdl/agent-extensions/issues/647)). An Edit shows
lines of the file in its result. A NotebookEdit changes a supplied file and
needs a prior Read, which the guard already denies there. A write replaces a
file that the researcher supplied. The deny matches the path text, so it also
applies to a `data/00_raw/` path in a directory that is not a project. That
directory holds researcher-supplied cohort
files with identifiers. The guard must never allow a call because its own check
failed or ran out of time ([#626](https://github.com/nq-rdl/agent-extensions/issues/626)).

### What Claude Code does when a hook fails

The [Claude Code hooks reference](https://code.claude.com/docs/en/hooks) says:

> On `PreToolUse`, a timed-out `command`, `http`, or `mcp_tool` hook doesn't
> block the tool call, except for hooks whose failure blocks the action.

> To block the action instead, set `"onFailure": "block"` on a `command`,
> `http`, or `mcp_tool` hook. Requires Claude Code v2.1.295 or later.

Both PreToolUse entries in `hooks/data-request/hooks.json` set
`"onFailure": "block"` and `"timeout": 10`. Use Claude Code v2.1.295 or later.
Claude Code reads `onFailure` from v2.1.295. This repository did not test how
an older client treats the unknown field. The watchdog and the error trap still
apply wherever the hook runs.

### The watchdog and the error trap

The guard starts as a small supervisor. The supervisor runs the check as a
separate worker in its own process group. Only the supervisor writes to the
hook output, so the hook can print one decision only.

- **Watchdog.** If the worker has not decided within 8 seconds, the supervisor
  prints a deny and stops the worker's process group. This covers a filesystem
  call that hangs in the kernel, such as `cd -P`, `[ -e ]`, `[ -d ]`, `[ -L ]`
  or `readlink` on a hung network mount. The walk budget cannot stop those
  calls. `SQLREVIEW_GUARD_DEADLINE` can make the deadline shorter, but not
  longer than 8 seconds.
- **Error trap.** The supervisor passes on the worker's result only when the
  worker exits with status 0. The worker must also print nothing (an allow) or
  one JSON line. A crash, a kill, another exit status or extra output gives a
  deny. If the supervisor itself stops before it decides, an `EXIT` trap
  prints a deny.
- **Failed checks.** Each pre-check of a path has three results: a problem,
  clean, or an error. A crash, a broken `jq` or `python3`, or a parse failure
  is an error and gives a deny. It is never read as clean.
- **Unreadable events.** An event that is empty or is not a JSON object gives a
  deny. A decision that `jq` and `python3` cannot print gives a fixed deny.
- **Failed field reads.** The guard denies when the read of `tool_name`,
  `file_path`, `notebook_path`, `path`, `glob` or `pattern` fails. It also denies when
  `tool_name` is missing or is not a string. It denies a Read, Write or Edit
  whose `file_path` is missing, empty or not a string, and a NotebookEdit whose
  `notebook_path` is missing, empty or not a string. A Grep or Glob with no
  `path` still means the working directory. A `path` that is present and is not
  a string gives a deny.

### Paths that start with `~`

A file tool may expand a leading `~` to the home directory. The guard cannot
know that expansion, and it would read `~/x` as a name below the project. Thus
the guard denies a Read, Write or Edit `file_path`, and a Grep or Glob `path`,
that starts with `~`. Use an absolute path or a path relative to the project.

### Paths with a blank at the start or end

The client trims a path (JavaScript `trim`) before it expands `~` and opens the
file. The guard checks the string as sent. A blank at either end would let the
two read different paths, for example ` ~` or `/project/data/00_raw `. Thus the
guard denies a Read, Write or Edit `file_path`, and a Grep or Glob `path`, whose
first or last character is one that `trim` removes. These are U+0020, U+00A0,
U+1680, U+2000 to U+200A, U+2028, U+2029, U+202F, U+205F, U+3000 and U+FEFF. A
blank inside a path, such as `src/my dir`, is allowed. Give a path with no
leading or trailing blank.

### Paths that NFC normalization changes

The client normalizes a path to the composed form (NFC). The guard compares
bytes. A directory named `Café` with a composed `é` is thus reached by the
decomposed name `Café` (`e` and U+0301), and the guard would see a different
name. NFC changes more than combining marks. It also joins Hangul jamo and
replaces characters such as U+212B (the Angstrom sign). The guard denies a
Read, Write or Edit `file_path`, and a Grep or Glob `path`, that NFC would
change. Give the path in composed (NFC) form. Without python3 the guard cannot
check a path, so it denies any non-ASCII path. The working directory is not
tested.

### The Grep and Glob walk

For a Grep or Glob, the guard looks beneath the search root. One `find` walk
lists each `data/00_raw` entry and each symbolic link, to a depth of 6. The walk
and the link resolution share a time budget: `SQLREVIEW_GUARD_BUDGET` seconds,
default 3, at most 7. The guard denies when the budget runs out. It also denies
when `find` reports an error, such as a directory that it cannot read.

- **Links.** The guard resolves each link to the end of its chain. It checks
  the budget before each link in the chain. A link that leads to a directory
  queues that directory for its own walk. The guard skips only a directory
  that it already walked or queued. A walk reaches only 6 levels, so a link into
  a directory below a walked one is still walked. Thus a chain of links through
  directories is followed to its end. More than 200 links or 201 walks gives a
  deny. Each walk after the first comes from a link, so the link cap bounds the
  walks.
- **Lexical root.** The client resolves `..` in a path by text, so `W/lnk/..`
  means `W` even when `lnk` is a link elsewhere. When the root as written
  differs from its physical path and is a directory, the guard walks both. It
  also runs the depth-7 check on both for a wildcard-only filter.
- **Prune.** A walk that starts above `.git` or `node_modules` skips each real
  directory of that name, because it is large and would use the budget. A
  `data/00_raw` inside one of them is therefore not seen. A symbolic link with
  one of those names is not skipped. The walk resolves it like any other link.
- **Links named `data`.** A link found by the walk whose own name is `data`, in
  any case, gets a check of its target. The guard denies when the target holds
  `00_raw`, whatever the target is called.
- **Roots at or inside `.git` or `node_modules`.** A walk from such a root
  would skip its own start and pass. Thus the guard denies a Grep or Glob root
  that has a `.git` or `node_modules` component, as written or after links are
  resolved. A root below a directory with such a name is also denied, for
  example a checkout inside `node_modules`. The depth-7 check skips every path
  that has such a component, so it cannot cover that root. A link found by the
  walk that leads into one of them also gives a deny, with its own text. Use a
  narrower path, such as `src/`, `sql/` or `skills/`.
- **Filter with `..`.** The guard denies a filter that contains `..`. It
  also expands braces and denies a segment that is exactly `..` after the
  expansion, so `.{.,x}/00_raw/*` is denied. A backslash can build `..` in
  some glob engines, as in `.\./00_raw/*`. The guard repeats the `..` check
  and the class check on the filter with every backslash removed.
- **Depth.** The walk stops at depth 6. A filter that is only wildcards, such as
  `**/*` or `**`, can reach any depth. For such a filter, the guard denies when
  anything exists at depth 7. Thus no deeper path is allowed without a read.
  For other filters, a `data/00_raw` deeper than the walk is not seen. This is a
  stated limit.

### Calls that the guard still allows without a check

These early exits allow the call. Each one is safe:

- A tool other than Read, Grep, Glob, Write, Edit or NotebookEdit. The guard
  does not govern it.
- A Write, Edit or NotebookEdit outside `.sqlreview/` and outside
  `data/00_raw/`. The guard governs only those two places for these tools.
- A Write inside `.sqlreview/` that passed its record checks, and an Edit or a
  NotebookEdit of a file that the store does not validate as a whole.
- A Read of a genuine small DVC pointer (`*.dvc`) or `.gitignore` file in
  `data/00_raw/`. These files hold hashes and rules, not values.
- A Read, Grep or Glob that passed every check above.

### Tools that the matchers do not cover

NotebookEdit takes its path in `notebook_path`. The source is the NotebookEdit
input schema of the Claude Code client. The hooks reference names the tool but
gives no field table. These built-in tools can still reach files without the
guard:

- `Bash`, `PowerShell` and `Monitor` run commands. A generated child adds a
  Bash guard. It does not match `PowerShell` or `Monitor`.
- `LSP` reads source files through a language server. The documentation does
  not give its input fields, so the guard does not match it.

`MultiEdit`, `LS` and `NotebookRead` are not in the current tools reference, so
the matchers do not name them.

### Codex

The source for this section is the Codex source at tag `rust-v0.173.0`
(`codex-rs/hooks` and `codex-rs/core/src/tools`). The Codex documentation site
was not reachable when this was written
([#631](https://github.com/nq-rdl/agent-extensions/issues/631)).

**Which Codex tools read files.** Codex 0.173.0 has no dedicated tool that
reads, lists or searches files. Each function tool sends `PreToolUse` with its
own name and its JSON arguments as `tool_input`.

- `view_image` reads a file by its `path` argument. The guard runs for it, and
  the adapter checks it as a Read of that path. Under `data/00_raw/` it is
  denied.
- `apply_patch`, `Write` and `Edit` reach the guard as before. The adapter reads
  patch headers as Codex does, including indented ones. With the opt-in
  `guard.require_lift_for_string_sql`, each checked path gets every line that
  the patch adds, because a later `Move to` can carry lines into a `.py` file.
  So a clean `.py` edit next to an added file with string-built SQL is denied.
- The shell tools (`exec_command`, `shell_command`) and code mode can read any
  file. This guard does not check them. A generated child adds a Bash guard for
  Codex.

**Residual risk.** An agent under Codex can read `data/00_raw/` through a shell
command, code mode or an MCP tool, unless another control stops it. The
skills tell the agent never to do this. That instruction is guidance, not
enforcement.

**What Codex does when a hook fails.** A hook that times out, exits with a
status other than 0 or 2, or prints invalid JSON fails. Codex 0.173.0 and later
block the call when the hook sets `"onFailure": "block"`. Without it, and on
every earlier version, the call goes ahead. Both PreToolUse groups set
`"onFailure": "block"` and `"timeout": 10`. Earlier versions ignore the key,
because their handler config does not refuse unknown fields.

**The adapter fails closed.** On a version without `onFailure`, the in-script
layers are the only protection:

- The adapter runs as a supervisor for the guard modes. It denies when its
  worker does not finish within 9 seconds, exits with a status other than 0,
  or stops before it reports.
- The guard's own watchdog (8 seconds) and error trap still apply.
- An event that is empty, is not JSON or is not a JSON object is denied.
