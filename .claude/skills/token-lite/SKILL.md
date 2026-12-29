---
name: token-lite
description: Low-token working rules for long jobs - reviewing many images or video frames, handing work to a new session, dispatching to parallel sessions, waiting on renders or queues. Use when a session is long or was idle over an hour, before reading several images, before messaging or starting another session, or when the user says 省 token, 交接, 換新會話, 額度不夠.
---

# Token-lite

Every request re-sends the whole conversation. So: keep it short, make fewer requests, and do not wake long conversations that have gone cold.

## Images

Before reading an image larger than 1280 px on its long edge:

```
python <this skill's folder>/scripts/shrink.py IMG [IMG...]      # then Read the printed paths
python <this skill's folder>/scripts/shrink.py IMG --crop x,y,w,h   # detail at full resolution
```

- Overview at 1280 first. For teeth, fingers, text or edges, crop that area from the original; never approve fine detail from the small copy.
- Read an image once. Write the verdict down and use that, not a second Read.
- Needs Pillow. If it is missing, ask before installing it.

## Handing off

Suggest a handoff when the task changes, or when the context is over about 150K and the session has been idle for an hour or more. Write `HANDOFF.md` in the project folder (update it, do not add new ones), at most 60 lines:

1. Goal and what counts as done
2. Decisions made, and what the user rejected and why
3. Current files, full paths
4. Next step, one concrete action
5. Open questions for the user

Then give the user one line to paste into a new session: `Read <full path>/HANDOFF.md and continue from "Next step".` Do not start that session or close this one unless asked. If work resumes within the hour and the task is the same, stay: the cache is still warm.

## Other sessions

- A message to an idle session makes it re-read its whole history. Send one complete message, not several. No "stand by" or "noted" messages.
- To run many jobs from one conversation, use the `dispatcher` skill.
- For a new job, prefer a new session with a short brief that names the files to read over an old session that happens to know the topic.
- Queueing, collecting and renaming files do not need the largest model. Suggest Sonnet or Haiku when starting such a session; the user decides.
- A side question that does not need the history belongs in a new session, not a fork: a fork carries all of it.

## Commands and waiting

- Combine steps into one script instead of many small calls. Print the result, not the log: `| tail -20`, `grep`, counts.
- Read the section you need, not the whole document.
- Long jobs: run in the background and wait for the completion notice. No polling.
