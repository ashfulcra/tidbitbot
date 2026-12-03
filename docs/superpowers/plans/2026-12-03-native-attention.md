# Native Agent Attention Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Display human requests from native Codex and Claude Code without Unblock enrollment.

**Architecture:** Read-only local adapters feed a cached, evidence-checked semantic classifier in the existing service. Passive hooks supplement history; coverage remains explicit when native trust or remote access is unavailable.

**Tech Stack:** Python, SQLite read-only, Claude Agent SDK file readers, tool-free Anthropic Messages HTTP, Pillow.

**Spec:** docs/superpowers/specs/2026-12-03-native-attention-design.md

## Global Constraints

- No new agent sessions, model polling loop, answers or approval decisions.
- Private files 0600; no credentials or real session evidence in Git.
- Freshness expires at 180 seconds; unknown coverage never appears quiet.
- Preserve existing hooks and native trust; no native database mutations.
- No changes to carousel delivery timing or approved colors.

## Review Focus

- Interrupted writes or busy databases must not become an empty inbox.
- A reply or new message invalidates cached waiting evidence before reclassification.
- Automation heartbeats do not answer an outstanding human question.
- One failed source cannot suppress fresh known attention from another.
- Invalid model evidence or hostile conversation text cannot fabricate an alert or execute anything.

### Task 1: Native read adapters

**Files:** Create native_readers.py, tests/test_native_readers.py; add optional pinned native requirements.
**Interfaces:** read_codex(home, limit=256) and read_claude(home, limit=256) return source coverage and bounded conversation dicts with source, session_id, title, messages (id,role,text,time), revision.
- [ ] Write synthetic SQLite and Claude message fixtures asserting main-thread selection, chronological final/user text, async prompt inclusion, ignored tool output, source failures and bounds.
- [ ] Run new tests and observe missing adapter failures.
- [ ] Implement read-only adapters with bounded reads and explicit coverage.
- [ ] Run adapter tests and full suite, then commit.

### Task 2: Semantic classifier and native feed

**Files:** Create native_source.py, classifier.py, tests/test_native_source.py, tests/test_classifier.py.
**Interfaces:** Classifier.classify(conversation, prior=None) returns validated waiting/clear/uncertain with evidence. NativeFeed.tick() atomically publishes snapshot and private cache; run(stop) shares existing process.
- [ ] Write tests for exact evidence, completion, replies, cached reuse/restart, unclassified/failed source, independent source success, bounds and stable identities.
- [ ] Observe failures, implement bounded tool-free HTTP and cached source reconciliation, run full suite, commit.

### Task 3: Passive events and display integration

**Files:** Create native_hooks.py, tests/test_native_hooks.py; modify server.py, attention.py, render.py and corresponding tests.
**Interfaces:** hook command accepts native JSON on stdin, appends minimal events privately, exits zero with no output; installer merges additive definitions. native_sources config selects NativeFeed instead of Fulcra Feed.
- [ ] Write tests for silent hooks, permission/tool-result lifecycle, definition preservation, partial-state rendering, source binding and health metadata.
- [ ] Observe failures, implement event reader and server integration, run full suite, commit.

### Task 4: Deployment, docs and acceptance

**Files:** README.md, examples/native-config.json; private installation config/audit only outside Git.
- [ ] Document scope, model/data handling, hook trust, source freshness and configuration.
- [ ] Run full suite and fresh whole-branch review; fix important findings with regression tests.
- [ ] Verify local real native discovery and semantic results, install release and additive passive hooks without bypassing trust, verify hardware requests and honest coverage.
- [ ] Publish generalized code, back up private recovery/config and record changes in infrastructure vault. Report remaining access/trust limits concretely.
