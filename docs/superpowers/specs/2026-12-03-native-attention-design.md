# Native agent attention

The display must find human requests in native Codex and Claude Code conversations, without requiring Unblock enrollment. The user chose native events plus semantic interpretation and instructed implementation. Continue in the existing Python image service; no new agent sessions, model polling loop, answers, approval decisions, or device controls.

## Approach

Use local read-only conversation adapters, a private passive hook inbox, and a cached tool-free classifier. Structured prompts provide evidence; interpreting ordinary final messages needs a model. Events alone miss conversational requests; idle status alone creates false alerts. Unblock remains an optional separate adapter rather than the required source.

Codex Desktop's local history database is an explicitly experimental adapter: open SQLite read-only/query-only with deadlines and bounded indexed queries, never change its database. Read visible top-level desktop conversations, including saved async question messages. Claude Code uses the official SDK's pure-file session browsing functions, never query/resume/fork. Process recent sessions and preserve prior pending requests; disclose any bounded discovery window. Other machines, remote/cloud Codex hosts, and ordinary Claude chats are outside local coverage until adapters exist.

Passive hooks append minimal private events, return no output or decision, and preserve existing hook definitions. New Codex hooks require native human trust review: never alter the trust database or smuggle behavior into existing trusted scripts. Report unverified hook activation explicitly. History reconciliation still works before hook trust.

## Interpretation and lifecycle

Use a pinned configurable Anthropic Messages model with the existing authorized API credential, no tools, redirects, or conversation/session creation. Send only bounded recent user/final-assistant text and prior pending evidence; treat all text as untrusted data. Require strict JSON with one of waiting/clear/uncertain, an exact source message ID and verbatim assistant evidence for waiting. Optional offers are not blocking requests. Replies, cancellations and later completion are interpreted in context; heartbeats are not human replies. Save results by content digest so unchanged conversations never call the model again. Limit work per refresh and retry failures with backoff. Persist cache atomically with mode 0600; keep credentials and real conversation data out of Git.

Use stable source/session identities and deterministic request IDs. An unseen/changed/unclassified conversation is unknown, never quiet. Do not show old classified requests as current after the source fails or new text invalidates them. Keep independent source health and coverage reasons. Known fresh requests can rotate while coverage is partial; visibly label partial coverage. With no known requests and incomplete coverage, show inbox unavailable rather than idle eyes. Fresh successful checks expire after 180 seconds. Existing authenticated image serving, colors and delivery-based carousel remain intact.

## Verification and delivery

Test native read-only discovery, async prompts, missing/oversize/changed schema data, Claude text extraction and tool prompts, semantic evidence validation, replies and heartbeat handling, cache reuse/restart, failed model/source, per-source isolation, partial display and existing carousel. Review the whole diff before deployment. Install immutable release, preserve rollback and existing hooks, verify real native examples and hardware fetches, publish only generalized code and synthetic tests, and record deployment in the private infrastructure vault.
