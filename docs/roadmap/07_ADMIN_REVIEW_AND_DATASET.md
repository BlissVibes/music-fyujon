# 07 — Admin Review Queue & Global Dataset

## Goal
The owner (admin) reviews donated songs/tags, approves the good ones, and exports a clean global dataset that the owner processes with Astra in bulk and later uses to train the local student model.

## Admin Role
- Custom claim `admin: true` on the owner's Firebase user (set via Admin SDK script).
- Admin-only routes `/api/admin/*` and `/admin` UI.

## Review Queue
- List `donations` where `status == "pending_review"`: song, contributor, tag counts, Math score, preview player.
- Actions: **Approve** (optionally grade 0–10), **Approve tags only**, **Reject** (reason), **Ban contributor**.
- Approved → `status:"approved"`, `adminGrade`, `reviewedAt`. Contributor gets credit + reputation points.
- Reputation: contributors with consistently approved donations get higher sample weight in exports.

## Dataset Export
`scripts/export_dataset.py --since <date> --out datasets/fyujon_<date>/`
- `sft.jsonl` — (analysis_lite → arrangement) pairs from approved mixes / gold exemplars.
- `dpo.jsonl` — preference pairs (chosen/rejected) from edits, cherry-picks, bad/good tags.
- `rewards.jsonl` — region sentiment + admin grades for reward modeling / GRPO.
- `manifest.json` — counts, weights, contributor ids (hashed), revoked ids excluded.

## Owner-side Astra Bulk Processing
- `scripts/astra_bulk_lessons.py` runs the owner's Astra over approved donations to extract "lessons" (rule refinements, playbook deltas), cached by donation id so each item is processed once.
- Lessons reviewed by the owner before merging into `COMPACT_ASTRA_PLAYBOOK` / global taste rules.

## Downstream
- Local student model training (Qwen3.5-9B / Qwen3-14B via Unsloth QLoRA SFT → DPO/GRPO with `src/scoring.py` rewards). See research notes in conversation / `docs/REMIX_THEORY_AND_ML.md`.
- Keep Astra vs Gemini splits labeled separately for the thesis.

## Acceptance Criteria
- [ ] Only admin can access queue/export.
- [ ] Exports exclude revoked and rejected items.
- [ ] Every approval/reject logged with admin uid.
