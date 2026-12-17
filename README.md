# tidbitbot

A small robot face for a Tidbyt display that tells you when an agent needs your attention.

When the inbox is checked and quiet, its eyes blink and look around. When a real decision needs you, it shows an alert face, the total requests waiting at the top, and the agent’s turn (for example `2/4`) beside a short agent label. Each successful image delivery after the configured minimum dwell advances one waiting agent; delayed fetches never skip agents and rapid retries retain the same turn. Health checks do not advance it; multiple requests from one agent share that agent’s turn. Unavailable or stale data shows **INBOX OFFLINE**. Temporary previews always say **TEST**.

Native alerts identify **CODEX** or **CLAUDE** from their source provenance. The platform repeats in the header alongside waiting-count and partial-coverage phases, and prefixes the agent name in the scrolling request, such as `2/4 CODEX SS NETWORK: APPROVE THE CHANGE`. Unknown provenance displays `SOURCE ?`; names are never used to guess a platform. The complete platform/name/request scroll finishes before any extra attention screen.

The display is read-only: it does not answer questions, approve actions, start agents or control other devices.

The bottom row scrolls the agent name and a request excerpt, for example `1/3 SS NETWORK: CHECK PATCH-PANEL JACKS`. “Singularity” is always abbreviated to “SS.” The marquee moves at 24 pixels per second with a short pause at the beginning and end. Its animation and display dwell extend as needed so the full line passes before the carousel switches agents. Changed request text refreshes the image and restarts its reading time. Display excerpts are bounded to 120 characters; full agent labels to 72. Images now contain request context, so keep the image URL private. The loopback health response omits request text.

Attention uses six rotating robot performances: radar, arcade visor, beacon, localized glitch, comet and a waving robot. Scenes change every eight seconds during a long request, and each agent gets a different starting look on the next carousel sweep, even with only one waiting agent. Brief callouts such as `NEED YOU`, `YOUR TURN` and `PING!`, tracking pupils, signal brackets, comet trails and small contrast bursts add motion around the face. The text strips remain separate from the effects, and `PARTIAL` coverage remains visible. After ten minutes and one hour, real waiting requests gain bounded reminder accents; their urgency label does not change. Idle eyes also wink and show occasional curious gestures. Hardware brightness stays at its configured level. Unknown and paused modes retain their distinct non-alert presentation.

Only requests waiting **more than one hour** receive extra full-screen cards and flashes. The complete message scroll always plays first, uninterrupted; one 2.8–3.6-second full-screen sequence follows it. There are no opening cards or mid-scroll interruptions, including for urgent requests. Before the one-hour threshold the robot and scrolling request remain visible without extra screens. Older pending requests can use solid neon fills, color-reversing flashes, oversized words, giant request counts and alternate full-screen layouts. Ordinary requests cycle cyan, magenta, violet and lime; actual source conflicts/uncertain actions use amber; explicitly urgent requests use red. Waiting age does not manufacture urgency. Flashes reverse at 0.5–0.7-second intervals. Animation duration, device dwell and carousel timing include the enabled post-scroll screen time. A changed severity/reminder level restarts the reading window. `PARTIAL` returns during the robot/detail portions; unknown, idle and paused states never receive takeovers. Hardware brightness remains at the configured setting.

## How it works

A Python service renders 64 × 32 animated WebP images. A Tidbyt running compatible [Tronbyt firmware](https://github.com/tronbyt/firmware) fetches them over your local network. The image service and optional inbox refresher run in one process; a model is not polled to animate the eyes.

Three source arrangements are supported:

- **Snapshot file:** your trusted inbox adapter atomically writes the documented JSON format. This works with other inbox systems too.
- **Native Codex + Claude Code:** read local conversation history and optional passive hook events. A tool-free classifier interprets changed conversation text, including ordinary human-action requests. Unchanged conversations reuse their private cached result; no new agent sessions are started.
- **Fulcra:** the service verifies the configured owner and owned deployment through Fulcra, then reads a compact owner-only summary. It checks `data-updates` by processing time, comparing counts within a fixed overlapping window. Unchanged counts retain unresolved items; changed counts trigger a full reconciliation. A full check runs at least every 15 minutes. A separately configured, trusted local summary command can provide the summary instead of the hosted endpoint.

The Fulcra inbox backend and any account-specific native reader are separate integrations, not included here. They must verify their source before returning a summary. No personal inbox, signing key, firmware image, Wi-Fi configuration, device identifier or house configuration is distributed in this repository.

## Requirements

- Python 3.11+ and Pillow with animated WebP support.
- A 64 × 32 display with firmware that can fetch animated WebP and read Tronbyt dwell/brightness headers.
- For Fulcra mode: an existing authorized `fulcra-api` CLI sign-in and your own compatible inbox summary provider.

The hardware integration has been exercised on a Tidbyt Gen1. Firmware installation, firmware OTA management and Wi-Fi provisioning are outside this package. Preserve your device's original firmware before changing it, and use firmware for your exact hardware revision.

## Run locally

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/init_config.py
.venv/bin/python server.py --config "$HOME/.config/tidbitbot/config.json"
```

The initializer creates an owned private config with a random image token and local state paths. It refuses to replace an existing config. Edit its `bind`, `port`, `brightness` (0–100) and `dwell_seconds` (1–300) as needed. Defaults are port 8768, brightness 30 and a 15-second display refresh. The default robot palette uses electric cyan eyes, hot-magenta accents, violet agent labels and cool-white counts on black. An optional `colors` object overrides individual states and the `accent`, `text` and `label` colors with `#RRGGBB` values, for example `"colors": {"attention": "#00f0ff", "accent": "#ff2bd6"}`. Restart the service after editing settings.

Configure your display to fetch:

```text
http://YOUR_SERVER_IP:8768/display/YOUR_PRIVATE_IMAGE_TOKEN.webp
```

Use the token from your private config. Treat the complete image URL as a credential. Keep this service on a trusted local network; it is not an internet-facing authentication service.

Local health is available at `http://127.0.0.1:8768/health`. It shows status, source coverage and fetch counters without question text. The health route is restricted to loopback. There are no HTTP write endpoints.

A fresh installation shows **INBOX OFFLINE** until a source is configured and checked. A preview is useful to check the display:

```sh
.venv/bin/python server.py --config "$HOME/.config/tidbitbot/config.json" --preview idle --seconds 120
.venv/bin/python server.py --config "$HOME/.config/tidbitbot/config.json" --preview attention --seconds 120
.venv/bin/python server.py --config "$HOME/.config/tidbitbot/config.json" --clear-preview
```

Previews expire after at most five minutes, including across restarts, and never modify the real inbox snapshot.

## Snapshot contract

Write the `snapshot_path` atomically from your trusted reader:

```json
{
  "source": "checked",
  "checked_at": "2026-01-01T12:00:00Z",
  "items": [
    {
      "request_id": "a-stable-id",
      "state": "needs_you",
      "agent_name": "Example",
      "created_at": "2026-01-01T11:55:00Z",
      "demo": false
    }
  ]
}
```

Replace the example dates with the actual source check and creation times. `checked_at` may also be Unix seconds. An unavailable source uses `"source": "unavailable"`. Never turn a failed read into an empty checked list.

Human-needed states are `needs_you`, `conflict`, `answer_conflict` and `uncertain_action`. Resolved states and answers awaiting agent pickup do not alert. Explicit demos are excluded. Optional item fields are `project`, `urgency: "urgent"` and `snoozed_until` (Unix seconds or timezone-qualified ISO time). The renderer rejects stale checks after 180 seconds, conflicting duplicate IDs and unknown states. Last-known data is never treated as a fresh check.

Set `"minimum_wait_seconds": 1800` in the private display config to show only requests waiting **more than 30 minutes**. The default is `0` (no age filter). The filter applies to every severity, displayed counts and rotation; newer requests remain in the source inbox and become eligible as time passes. A request without a verifiable creation time remains unknown when filtering is enabled. This setting does not change the separate one-hour threshold for extra post-scroll screens.

## Fulcra configuration

Add a `source` object using [examples/fulcra-source.json](examples/fulcra-source.json). Supply your own owner UUID, owned deployment UUID, exact Fulcra deployment origin, inbox annotation ID and absolute CLI path. Do not add an access token to the config. The existing CLI supplies it in memory.

The owner-authenticated `GET /api/unblock/display` provider must return:

```json
{
  "source": "checked",
  "principal": {"kind": "owner", "id": "YOUR_OWNER_UUID"},
  "annotation": "MomentAnnotation/YOUR_ANNOTATION_UUID",
  "checked_at": "2026-01-01T12:00:00Z",
  "items": []
}
```

Items use the snapshot fields above, with UUID request IDs, a boolean `demo`, a bounded `agent_name` and the actual folded state. The provider must preserve unresolved conflicts and verify the entire authoritative source before declaring an empty inbox. It need not return question text, enrollment credentials or historical renewal records.

For an existing trusted local reader, optionally add `summary_command`, an array containing an absolute executable path and fixed arguments. It must output only the same verified JSON summary and exit successfully within 35 seconds. No shell is invoked and the display service does not pass its token to the command. Such a command runs with the service account's authority: configure only a reader you trust. Keep its private code and credentials outside this repository.

Fulcra mode binds the cache to the configured owner, project, origin and annotation. Account or binding changes fail closed. Cache and change checkpoints live together in the private snapshot; items are stored once. Changes arriving during a reconciliation are checked again. A failed refresh remains unresolved until a successful full read, even if a later change count appears quiet.

## Native Codex and Claude Code

Install `requirements-native.txt` instead of `requirements.txt`, then add a `native_sources` object using [examples/native-source.json](examples/native-source.json). Choose this arrangement instead of `source`; they cannot both be authoritative. Supply your own absolute home, cache, event and classifier-credential paths. The credential file must be owned by the service account, mode `0600`, and contain `{"api_key":"YOUR_ANTHROPIC_API_KEY"}`. Keep it outside the checkout. The example pins the tested `claude-sonnet-4-6` model; it is configurable.

**Data handling:** bounded recent user messages, user-facing assistant messages (including progress), native question answers and previous classification evidence are sent to Anthropic's Messages API. Progress can confirm a prerequisite is complete before a final answer or the end of a turn. No tools, file operations or agent sessions are available to that request. Tool output, reasoning and standalone browser-completion markers are excluded, except answers correlated to Claude's question/plan tools. Credentials never enter snapshots or display images. Cached decisions and source quotations remain in private local files. API usage is billable. Changed conversation content and changed classification policy are rechecked, with at most three concurrent calls, a 48-call refresh budget and a 90-second classification deadline. Failed calls back off for five minutes; unresolved work remains unknown. Model results require source quotations and a conservative English request guard, but semantic interpretation can still be mistaken.

Native attention means **current work is actually blocked on its human**, not merely that a thread contains an unanswered question. Each classified alert requires a verbatim `blocking_quote` explaining the current task dependency in the same source message as the required action. Optional preferences, dormant discussions, invitations to continue and feedback questions alone do not qualify. Cached decisions are rechecked when this policy changes, while independently verified completion facts are retained within the same source binding. Classifier uncertainty does not manufacture a blocker or resolve a task.

Codex Desktop history uses its **private, experimental local SQLite schema**, read-only with query deadlines and no native SQL writes. If WAL sidecars are unavailable, the reader refuses to create them and reports an unavailable source. Claude Code uses the SDK's documented file-only session browsing functions, never its agent `query`, resume or fork functions. Discovery is limited to 256 recent sessions per provider and a 30-day initial Claude window. Up to 128 prior pending sessions per provider receive additional targeted checks beyond those bounds. A bounded conversation that cannot be checked remains unknown. This version does **not** monitor other computers, remote/cloud Codex hosts or ordinary Claude chats.

Repeated Claude scheduled runs are reconciled by native job name and project scope. The scheduled prompt is metadata, not a human answer. Original message times come from bounded, read-only native JSONL timestamp fields because the SDK omits them; file modification time never proves that a blocker was resolved. A tool-free model separates distinct decisions, groups retries, and can retire a failure only with exact later evidence. Prior open requests must remain accounted for. Requests and resolution evidence are protected within the bounded history window; sampling and overflow remain explicitly partial. Fresh native approval hooks keep their original session identity.

**Scheduled-task alert policy:** show an alert only when the task itself is currently blocked or explicitly needs human interaction for its own work. This applies to native Codex automation chats and Claude scheduled jobs. A completed check reporting a failed condition, an already-notified hold, or another agent's open issue does not qualify. Classifications distinguish an actual task blocker from a required human action, with exact source evidence. Previously displayed reports can be excluded with a recorded reason; exclusion never resolves, approves or cancels the underlying matter. Interactive-agent requests keep their existing behavior.

Different jobs in the same project may also report the same concrete decision. A separate cached grouping pass can combine those verified reports only as a complete partition of the original requests, preserving every source quotation. Different subjects/accounts remain separate. Grouping cannot answer, dismiss or resolve anything. Alert footers show a concise action summary; private snapshots retain verbatim evidence for inspection. These semantic checks can still be wrong, and incomplete grouping is reported as partial coverage.

A scheduled `human_action` needs a direct request in its source evidence. Third-person reminders that someone still needs to decide an old hold are reports; explicit source evidence that no new alert was sent excludes that historical item without declaring its underlying decision resolved. Independent current direct requests in the same report and actual blockers preventing the scheduled job itself from running remain eligible. Related historical requests require their own source proof before exclusion.

Scheduled alerts also expire when their primary source evidence is older than **24 hours**, even if a cache or snapshot was just refreshed. Configure `native_sources.max_scheduled_evidence_age_seconds` to change this lifetime. Only an actual recent source request or blocker can confirm freshness; file modification, discovery and polling times cannot. Missing or invalid source times remain unknown. Explicit reaffirmations can preserve the original waiting age through their verified related requests, so the minimum display-age filter does not restart. Expiry changes display eligibility only and does not resolve the underlying task. Interactive session requests retain their existing lifecycle rules.

An interactive request may be completed during progress in the same or another chat. Before displaying older interactive requests, a bounded, tool-free reconciliation pass checks later related assistant messages for an explicit outcome for the same project, subject and action, alongside the current terminal context. Shared words/titles are retrieval hints only. Exact later source evidence is required; generic completion phrases, scheduled issues and native approval hooks cannot clear permissions through this path. Verified completions are retained against the request's identity and text. Unrelated activity, a changed context window or missing new evidence does not turn completed work back into a request. Only an explicit, source-verified later retraction or renewed need reopens that same request; a distinct new question gets its own identity. New source activity prompts rechecking and uncertainty remains visible in coverage. Open questions and verified lifecycle evidence receive protected context slots and targeted reads. An intact recent message remains eligible even if an older part of its conversation exceeded the context limit. This changes the display projection only; no agent is answered, resumed or cancelled.

Native history does not prove that every live approval dialog is visible. Optional passive hooks supplement it: `native_hooks.merge_hooks(existing_config, provider, argv)` returns additive definitions without replacing existing hooks or unrelated settings. `argv` is the absolute Python path, absolute `native_hooks.py` path, `capture`, `--db`, and your private event database path. Save the merged result to your own Codex `hooks.json` or Claude `settings.json`, preserving an original backup. The helper captures bounded metadata; it never allows, denies, answers, resumes or interrupts anything. Codex Stop emits only neutral `{}`; other events emit nothing. It records no shell command, tool output or credential. Unconfirmed hook requests expire after 180 seconds and are reconciled against later conversation evidence.

**Codex requires the human to review and trust newly added hook definitions** in Settings → Hooks or **Review hooks**. Do not edit its trust store or install hooks as managed policy to bypass that review. Existing sessions may need to reload hook configuration; activation is not proven until a real native event arrives. Hook presence alone never certifies full coverage.

The display alternates **PARTIAL** with the waiting count when some coverage is incomplete. Fresh verified blockers still rotate. A fresh partial native scan with no verified blocker shows **PARTIAL / NO ALERT**; a scan in progress shows **CHECKING / INBOX**; unavailable or stale source reads show **INBOX OFFLINE**. None of these states claims a complete quiet inbox. Each provider's evidence expires independently after 180 seconds. Replies invalidate old published requests before model work; completions publish independently. Oversized caches/snapshots are bounded and explicitly partial rather than blocking all future updates. `/health` lists provider counts and reasons so local history, missing hooks and unsupported hosts are distinguishable.

## Tests and running continuously

```sh
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -v
```

The suite covers source failures, owner/origin checks, change-count reuse, conflict handling, restart caches, bounded JSON, preview expiry, WebP decoding, connection limits and HTTP read-only behavior.

Use your system's process supervisor to run `.venv/bin/python server.py --config /absolute/path/to/private/config.json` after startup, with this checkout as its working directory. Keep config, snapshots, logs and credentials outside the checkout. No scheduler, launch job or recurring agent is installed automatically. Code, visuals and service settings can be changed on the server without reconnecting USB; the display fetches the new images on its next refresh. Firmware updates are managed separately.

## License

MIT. Tronbyt firmware, Pillow and any inbox backend retain their own licenses.
