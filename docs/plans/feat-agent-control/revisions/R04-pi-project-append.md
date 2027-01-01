---
artifact: revision
r: 4
date: 2027-01-01
generated_by: sassy-plan@0.19.16
status: applied
confirmed: true
supersedes: []
depends_on: []
phases: [P5]
commit: 7d17c89
---

# R04 — no one-line instruction for a Pi project with its own append file

## Asked

> Point number four, which is Py session in a project with its own append system, get no one-line instruction. I would accept if you would explain to me what the drawbacks of this are. That is that is fine.
>
> Accept everything except for the alias one

## Shared context

> So I'll answer the decisions that you need from me first. The first one is that D6 was wrong and that a store lock was added. Does this mean that concurrent writes are safe now? Yes, I do remember that using new or clear using those commands in py or cloud usually spawned the session outside of our software and that was something that had to be fixed. So I do hope that you have fixed that. And if that is the case then I do accept. List is something that doesn't need to be in the UI or in the colon command because the user already has the list of upfront, so that is okay. Point number four, which is Py session in a project with its own append system, get no one-line instruction. I would accept if you would explain to me what the drawbacks of this are. That is that is fine. I am fine with the word moved as opposed to no change. Me an example of such a gold command that would use the current directory and then we can decide. Did we not decide to remove the shell alias and instead since we have the CLI now the alias name essentially points to the CLI and there's no alias anymore? Is that not the case?And then from the findings or the reviewer suggestions, please fix the breaking TMUX tests.
>
> (next message)
>
> Accept everything except for the alias one I want us to think about this from a consumer perspective because this is something that will have to be used by other users as well and I want people to have as easy open installation as possible that includes updates as well as to think about that right now it's pretty good but we don't have proper we don't have a way to update we also don't have a way to install and so that is something that we need to think about right now I believe if we just switch the alias to as you suggested that would be okay switching the alias or replacing the alias with a real command that would be okay and then later on I want us to have some kind of follow-ups from this whole plan and then once we wrap this plan up you can give me those follow-ups and then I can work on them some other day

## Items

- **R04.1 — amend · P5.** A Pi session in a project with its own `.pi/APPEND_SYSTEM.md` gets the skill, the command and the session id but not the one-line instruction, because Pi's flag replaces that file and passing the project file explicitly would bypass Pi's trust check. An existing global file is passed ahead of the instruction.
  - Superseded: D18 "Injection is three launch-line additions that live only in that session: the skill, a one-line instruction carrying D17, and the `sassy-code` command on `PATH`" (the instruction, for that case only).

## Interview

- **R04-Q1 — accept the exception?** Drawbacks given: unprompted mirroring is less reliable in such projects since it rests on the skill description alone; in an untrusted project Pi loads the global file and the instruction is still dropped; no such file exists on the user's machine today. Recommendation: accept.
  - Answer: "Accept everything except for the alias one" (confirmed).

## Recorded

Plan gained D29, an exception to D18's one-line instruction. The code landed with P5 in d3dacf4 (`panes._appended_prompts`).
