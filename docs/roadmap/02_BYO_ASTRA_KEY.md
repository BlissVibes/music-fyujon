# 02 — Bring-Your-Own Astra Key

## Goal
Users pay for their own Astra usage. The owner's ChatGPT subscription is never spent on other people. Astra is used **only** for timeline layout.

## Why a change is needed
Today `src/arrange_runner.py` runs `codex exec` on the owner's **ChatGPT subscription login**. That can't be split per user. Multi-user mode calls the **OpenAI API** directly with each user's own API key.

> **Open question:** confirm `gpt-6.3-astra` is available via the public OpenAI API (vs Codex/ChatGPT only). If not, use the strongest API model and keep Codex for the owner's local mode.

## Scope of Astra (strict)
| Feature | Uses Astra? | Billed to |
|---|---|---|
| Generate mix (`analysis.json → arrangement.json`) | ✅ | user key |
| Re-cook section (timeline region only) | ✅ (small) | user key |
| Send Back to Kitchen (regen timeline) | ✅ | user key |
| Stem separation, analysis, scoring, hill-climb, render, Rave.dj import | ❌ local | free |
| Training Mode tagging | ❌ | free (see doc 06) |
| "Learn from my tags" personal profile | ✅ optional | user key (doc 08) |

No Gemini is required anywhere in the product pipeline.

## Key Handling
- User pastes key in **Settings → Astra Key**; validated with a cheap `models.list` call.
- Stored **encrypted server-side** (AES-GCM with a server secret / Google Secret Manager / KMS) under `users/{uid}/private/keys` (rules: no client read; server only). Alternative "browser-only" mode: key kept in `localStorage` and sent per request, never persisted server-side.
- Never logged; logger redacts any `sk-` pattern.
- Per-user spend guardrails: max reasoning effort, max calls/day, show estimated tokens before each call.

## Backend
- `src/astra_client.py`: `arrange_with_api(prompt, schema, model, effort, api_key) -> dict` using Responses API + structured outputs (`json_schema`, strict).
- `arrange_runner.run_astra(provider="api"|"codex")` — `codex` remains for owner local mode.
- Log per call: uid, model, effort, input/output/cached tokens, cost estimate, latency (no key).

## UI
- Settings panel: key field, test button, effort default, daily cap, usage meter.
- Before any Astra action: confirmation chip "≈ 2.1k in / 3k out tokens on your key".
- If no key: Astra buttons disabled with a "Add your key" link.

## Acceptance Criteria
- [ ] With no key, user can still import, separate, edit, render, tag.
- [ ] With key, mix generation bills only that user (verified in their OpenAI usage).
- [ ] Keys never appear in logs, Firestore client reads, or network responses.
- [ ] Owner local mode still works via Codex subscription.
