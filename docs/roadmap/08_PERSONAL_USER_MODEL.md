# 08 — Personal User Model ("Learn From My Tags")

## Goal
Let a user optionally spend **their own** Astra tokens to turn their tags/edits into a personal taste profile that improves their future mixes — and, if they opt in and the admin approves, the global model.

## Level A — Personal Taste Profile (user's key)
- Button: **Learn from my tags** (shows estimated tokens first).
- Sends a compact summary of the user's recent tags, edit diffs, gold exemplars, and preferences (not audio) to Astra.
- Astra returns a short structured profile (≤300 tokens), e.g.:
  ```json
  {"prefers":["8-bar vocal swaps","filtered intros"],"avoids":["double bass overlap","hard section cuts"],
   "defaults":{"crossfade_bars":4,"vocal_gain_db":1.0},"confidence":0.7}
  ```
- Stored at `users/{uid}/profile/taste` with version history; user can view/edit/reset.
- Injected into that user's future Astra arrangement prompts only (respecting the token budget in doc 03).

## Level B — Contribute to Global Model (opt-in + admin review)
- If donation is enabled (doc 06), the profile + its source tags are attached to donations.
- Admin approves (doc 07) → lessons merged into global rules / dataset with credit.

## Later: Fine-tuned Personal Adapters
- When the local student model exists, train small per-user LoRA adapters from the user's data (owner GPU or paid tier). Profile JSON remains the cheap default.

## Acceptance Criteria
- [ ] Runs only on the user's key, only when clicked.
- [ ] Profile never shared with other users unless donated + approved.
- [ ] Measurable: user's next mixes need fewer edits (edit-diff count trends down).
