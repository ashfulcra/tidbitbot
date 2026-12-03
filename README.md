# tidbitbot

A small robot face for a Tidbyt display that tells you when an agent needs your attention.

When the inbox is checked and quiet, its eyes blink and look around. When a real decision needs you, it shows an alert face, the total requests waiting at the top, and the agent’s turn (for example `2/4`) beside a short agent label. Each successful image delivery after the configured minimum dwell advances one waiting agent; delayed fetches never skip agents and rapid retries retain the same turn. Health checks do not advance it; multiple requests from one agent share that agent’s turn. Unavailable or stale data shows **INBOX OFFLINE**. Temporary previews always say **TEST**.

The display is read-only: it does not answer questions, approve actions, start agents or control other devices.

## How it works

A Python service renders 64 × 32 animated WebP images. A Tidbyt running compatible [Tronbyt firmware](https://github.com/tronbyt/firmware) fetches them over your local network. The image service and optional inbox refresher run in one process; a model is not polled to animate the eyes.

Two source arrangements are supported:

- **Snapshot file:** your trusted inbox adapter atomically writes the documented JSON format. This works with other inbox systems too.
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

Local health is available at `http://127.0.0.1:8768/health`. It shows status and fetch counters without question text. The health route is restricted to loopback. There are no HTTP write endpoints.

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

## Tests and running continuously

```sh
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -v
```

The suite covers source failures, owner/origin checks, change-count reuse, conflict handling, restart caches, bounded JSON, preview expiry, WebP decoding, connection limits and HTTP read-only behavior.

Use your system's process supervisor to run `.venv/bin/python server.py --config /absolute/path/to/private/config.json` after startup, with this checkout as its working directory. Keep config, snapshots, logs and credentials outside the checkout. No scheduler, launch job or recurring agent is installed automatically. Code, visuals and service settings can be changed on the server without reconnecting USB; the display fetches the new images on its next refresh. Firmware updates are managed separately.

## License

MIT. Tronbyt firmware, Pillow and any inbox backend retain their own licenses.
