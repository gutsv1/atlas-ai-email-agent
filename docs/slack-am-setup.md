# Atlas — Slack Channel Setup for AMs

Goal: give each AM a private Slack channel that talks directly to Atlas, with
their own isolated conversation (no cross-talk between AMs).

## Architecture

```
#am-casey   →  session "casey"   (own history, own context)
#am-blake →  session "blake"
#am-drew     →  session "drew"
#am-emery   →  session "emery"
#am-finley     →  session "finley"
```

- Each channel connects to its **own chat session** on Atlas.
- Each session has its own conversation history + 200k context budget → clean isolation.
- **Shared memory**: durable client facts (profiles, positioning, quirks, copy memory)
  live in the agent's memory wiki, which is shared across all sessions. So knowledge
  carries across AMs; the live *conversation* stays per-session.
- Replies post back to the channel that sent the message. Flat channel replies —
  **no thread support**. With one channel per AM, this doesn't matter.

## Setup — one channel at a time

Repeat this 5× (once per AM). Do the first one fully, then smoke-test it before
rolling out the rest.

### 1. Create the Slack channel

Names (lowercase, no spaces):

| AM        | Channel            |
|-----------|--------------------|
| Casey   | `#am-casey`  |
| Blake | `#am-blake`|
| Drew     | `#am-drew`    |
| Emery Stone   | `#am-emery`  |
| Finley Brooks     | `#am-finley`    |

Keep them private (invite the AM + whoever should see). Optionally invite the AM's
manager as a read-only observer.

### 2. Open a new chat session on the agency

1. In the dashboard, open a **new chat** with Atlas.
2. Name the session after the AM (e.g. title = `AM — Casey`).
3. Keep it open — this is the session the channel will bind to.

### 3. Connect the session to the channel

1. In that session's **chat header**, find the Slack connect control.
2. Select the matching channel (`#am-casey`, etc.).
3. Confirm the connection.

### 4. Smoke test (first channel only)

1. In `#am-casey`, send: `hi, this is a test from Casey`.
2. Expect a reply back in the same channel within a few seconds.
3. Send a second, client-specific question (e.g. `what's the status on the Initech Audio sample?`)
   and confirm the reply references the right client — proves memory is shared correctly.

**If the round-trip works and the answer is client-aware, proceed to roll out the
remaining four channels the same way.**

## Before go-live — verify these two unknowns

These can't be confirmed from inside the agent; test them on the first two channels:

1. **Concurrency** — two AMs messaging at the same moment. Both should get independent
   replies with no cross-talk. Test by having Casey and Blake message ~simultaneously.
2. **Rate/shared limits** — whether the platform throttles multiple Slack-connected
   sessions on one agent. Watch for dropped or delayed replies during the concurrency test.

## What AMs should know

- Message the channel like a DM. Atlas answers in-channel.
- No threads — each AM has their own channel instead, so keep one topic per message.
- Context carries **within** a session, not across AMs. If an AM starts a new session
  later, they lose their prior chat history (shared client *facts* survive via memory).
- Durable client knowledge is shared across AMs automatically — an AM asking about
  Globex Ordering will get the same profile facts as any other AM.

## Roll-back

If a channel misbehaves, disconnect the session from the channel (chat header) and
reconnect. This does not delete the session's history or shared memory.
