# Writing jobs

Production has checkable results. Writing is mostly taste, and taste gets lost when it is relayed. So the user talks to the writer directly while ideas are open; you handle everything before and after.

## Stages

| Stage | Who the user talks to | Ends with |
|---|---|---|
| 1. Idea | the writing session | one paragraph the user said yes to |
| 2. Outline | the writing session | beats, one line each, with length |
| 3. Draft and revisions | you, for concrete notes; the writing session, when the user wants to riff | `script-vN` file |
| 4. Cold read | nobody | what a reader understood |
| 5. Lock | you | user says it is final; job `done` |
| 6. Shot list | you | one row per shot; production jobs need this job |

## Starting

One job for stages 1-3, title "<episode> script". Fill in the brief: series rules that apply, target length, who must appear, what earlier episodes already used. Give the user the session's name and say: talk there until the outline is settled, then come back here; after a break of an hour, come back here first and a new session will pick it up.

Add to the job file, under "Limits":
- Offer two or three really different directions, not variations of one.
- Write to a new version file each round, never over the old one.
- Keep "Decided, and tried without success" current while talking: lines the user liked, word for word; lines and jokes they rejected, word for word, with their reason. A new writer without this list will pitch the same rejected joke.
- Do not start on shots, prompts or images.

While the user is talking there, the job is `running`. Do not message it.

## Checking

"Accept when" holds only what can be checked: running time read aloud, number of lines, every setup paid off, no contradiction with series rules, no reused gag. Whether it is good is the user's call; never report a script as "good", report what changed and what is open.

Cold read: a new session (`claude-opus-5-6`, effort medium) gets only the script, not the brief. It answers: what happened, what does each character want, where did it get confusing or slow, which line would you cut, what did you expect at the end. Pass the user the disagreements with the intent, not a score.

The three-rounds rule does not mean stop here. It means a new session with the same job file; a fresh reader often fixes what the first one is stuck on.

## After the lock

Copy the script to a file marked final only after the user's yes. If the script changes later, do not edit quietly: list the shots, voice lines and finished clips it affects and what redoing them costs, ask, then set those jobs to `rework` with the reason.
