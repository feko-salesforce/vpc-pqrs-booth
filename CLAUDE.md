# Claude CLI entry point

Read `AGENTS.md` first, then `docs/WORKFLOW.md`, then your task: `python3 scripts/workflow.py context <task>`.

Project specifics: booth app checks are `cd booth && npm run check`; Salesforce metadata is deployed only
through `python3 scripts/workflow.py sf ...`; the core spec is `docs/agent/spec.md`; synthetic data only.


- Use a unique session ID per agent window (for example `felipe-auth-a1`) and your own `.worktrees/<task>`.
- See the board with `python3 scripts/workflow.py board`; pick ready work with `workflow.py ready`.
- Asked for work that is not on the board ("implement X")? Add it first with `workflow.py task add <id> ... --assignee "$(git config workflow.human)"`,
  then claim it. Asked only to "create a task"? Add and assign it, nothing more.
- Claim before editing (`scripts/claim.sh <task> <session>`). Overlap flags are warnings: read them, keep to
  your `owns` paths where you can, and mention unavoidable shared edits in a NOTE log.
- Commit small checkpoints and publish them with `scripts/publish.sh <task> <session>`.
- Report progress with `scripts/log.sh <session> <task> PROGRESS "<brief update>"`.
- Run `workflow.py check <task> <session>` before each commit. If anything prints **SPEC CHANGED**, **SPEC FILE DIFFERS** or **UNDERSPECIFIED**, read the new context, adapt (thin spec: ask, or `task edit --draft`), then `workflow.py ack <task> <session>`.
- Follow the **Repo rules** block in `context` (branch, commit and PR title formats, forbidden paths). On **RULE**, reword commits (`git commit --amend`) or ask your human; never weaken a rule yourself.
- When the acceptance criteria are met and checks pass, `scripts/merge.sh <task> <session>`. If the merge
  policy refuses (conflict, failed checks, approval needed), fix what you can or release to `review`.
- Logs are reports, not proof a process is running. Never claim a teammate's task because it looks stale.

Do not print credentials or commit transcripts/secrets.
