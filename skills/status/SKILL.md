---
name: status
description: Show the board of an AgentsMosaic track - its tasks by state, what is ready, what is claimed, and what is waiting for the developer. Use when the user asks where a track stands. Takes an optional track id or name.
argument-hint: [track id or name]
---

# Show a track's board

Track: $ARGUMENTS

1. Run `agentsmosaic status <track>` (leave the track out to use the current branch's track). If the current branch
   belongs to no track and none was named, run `agentsmosaic track list` and show the tracks instead.
2. If tasks are claimed, also run `agentsmosaic check <track>` to see how long each has been out and whether it is
   still moving.

Then tell the user, briefly:

- the track, its kind, and its integration branch;
- how many tasks are in each state;
- what is claimed, and for how long;
- what is ready to run, and what waits and why (`agentsmosaic ready <track>` gives the reasons);
- tasks awaiting input, with each question in one line;
- dropped tasks, with each reason in one line;
- any warning the board printed: a pause, a passed token budget, or changed git hooks or config.

End with the one next step that applies: `/mosaic:work` to continue, `/mosaic:answer` when questions are open, or
nothing when the track is closed.

This skill only reads. Do not claim, land or change anything.
