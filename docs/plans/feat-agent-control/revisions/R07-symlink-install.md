---
artifact: revision
r: 7
date: 2027-01-01
generated_by: sassy-plan@0.19.16
status: applied
confirmed: true
supersedes: []
depends_on: []
phases: [P5]
commit: a7fede8
---

# R07 — install as a real command, not a shell alias

## Asked

> Did we not decide to remove the shell alias and instead since we have the CLI now the alias name essentially points to the CLI and there's no alias anymore? Is that not the case?
>
> right now I believe if we just switch the alias to as you suggested that would be okay switching the alias or replacing the alias with a real command that would be okay

## Shared context

> So I'll answer the decisions that you need from me first. The first one is that D6 was wrong and that a store lock was added. Does this mean that concurrent writes are safe now? Yes, I do remember that using new or clear using those commands in py or cloud usually spawned the session outside of our software and that was something that had to be fixed. So I do hope that you have fixed that. And if that is the case then I do accept. List is something that doesn't need to be in the UI or in the colon command because the user already has the list of upfront, so that is okay. Point number four, which is Py session in a project with its own append system, get no one-line instruction. I would accept if you would explain to me what the drawbacks of this are. That is that is fine. I am fine with the word moved as opposed to no change. Me an example of such a gold command that would use the current directory and then we can decide. Did we not decide to remove the shell alias and instead since we have the CLI now the alias name essentially points to the CLI and there's no alias anymore? Is that not the case?And then from the findings or the reviewer suggestions, please fix the breaking TMUX tests.
>
> (next message)
>
> Accept everything except for the alias one I want us to think about this from a consumer perspective because this is something that will have to be used by other users as well and I want people to have as easy open installation as possible that includes updates as well as to think about that right now it's pretty good but we don't have proper we don't have a way to update we also don't have a way to install and so that is something that we need to think about right now I believe if we just switch the alias to as you suggested that would be okay switching the alias or replacing the alias with a real command that would be okay and then later on I want us to have some kind of follow-ups from this whole plan and then once we wrap this plan up you can give me those follow-ups and then I can work on them some other day

## Items

- **R07.1 — amend · P5.** The README recommends installing `sassy-code` as a symlink to `main` in a directory on `PATH`, in place of the shell alias, so the injected shim is found first inside a launched session and its bare-call refusal holds. `main` gets no refusal of its own. Proper install and update are a follow-up.
  - Superseded: D11's "today there is no executable, only an alias to `main`" as the documented install.

## Interview

- **R07-Q1 — how to close the alias bypass of the bare-call refusal?** Options: `main` refuses a bare call inside a launched session, or the alias is replaced with a real command. The user declined the first and chose the second, with install and update to be thought about as a follow-up.
  - Answer: "replacing the alias with a real command that would be okay" (confirmed).

## Recorded

Plan gained D32 and deferred item F8, superseding the alias as the documented install. README installs a symlink to `main`; skill, glossary, architecture and the live-checks entry agree. `main` unchanged.
