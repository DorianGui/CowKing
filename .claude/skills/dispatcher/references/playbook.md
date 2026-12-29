# Building the playbook

The project's files are the source of truth. The playbook only says where to look, so a worker reads two sections instead of the whole archive. It never copies parameters: a copy goes stale, a pointer does not.

## Build it (one job, once per project)

Give this to a worker (`claude-sonnet-5-6`, effort medium), not to yourself. Brief:

- Start from the project's index file. Follow it; do not scan the disk.
- Write `dispatch/playbook.md`, at most 100 lines, one block per step: shot list, start and end frames, video, voice, lip sync, edit, subtitles and sound, final checks. Use the project's own steps if they differ.
- Each block has:
  - **Read:** full path in backticks, plus the section heading
  - **Tool:** script or workflow path in backticks
  - **Good example:** one approved result
  - **Pitfalls:** path and section where they are written down
  - **Needs / uses:** what must be finished first; gpu, browser or credits
- Open each file far enough to confirm that the section exists and is current.
- Not in the index: write `MISSING: <what>`. Do not search elsewhere and do not invent it.
- Two files disagree: write `CONFLICT:` with both paths and both values. Do not choose, even if one is newer.

Then run `D check-playbook`, and bring the user only the MISSING and CONFLICT lines, as short questions.

## Keep it true

- MISSING means it has to be made: a job of its own, with the user's yes, saved where the project's rules say and added to the index, then linked here.
- A new setting or pitfall goes into the project's own file, not here. The worker that found it proposes the line in its job file; you ask the user before a rule changes.
- `GONE` paths: look the file up in the index again. If the index is wrong too, tell the user.
