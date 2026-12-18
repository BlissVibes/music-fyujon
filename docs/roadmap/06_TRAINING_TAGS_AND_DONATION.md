# 06 — Training Tags (User-side) & Opt-in Data Donation

## Goal
End users only **tag**; they spend no tokens. All tags/edits are logged to their account. The owner runs Astra over the aggregated, consented dataset in bulk on the owner's side.

## What Users Can Tag (no tokens)
- Region sentiment: good / interesting+ / middle / interesting− / bad.
- Critique reasons (BPM mismatch, voices overlap, dropout, key clash, low-end clash, …).
- Overall verdict + note.
- 🔥 OMG I Cooked gold exemplars (3× weight).
- Implicit signals: edit diffs vs Astra baseline (`src/edit_tracker.py`), cherry-pick takes/skips (doc 05), merges/rejects (doc 04).

## Storage
```
users/{uid}/projects/{pid}/training/{tagId}
  type: "region"|"verdict"|"gold"|"edit_diff"|"preference"
  mixId, version, bars:[s,e]?, sentiment?, reasons[], note, createdAt
users/{uid}/settings.donation = {enabled:false, scope:"tags_only"|"tags_and_mixes", updatedAt}
```

## Donation (opt-in, default OFF)
- Settings toggle: "Help train the Fyujon model with my tags and edits."
- Scopes: tags only / tags + arrangement JSON. **Audio is never donated** unless explicitly shared.
- Per-project override (donate this song / don't).
- User dashboard: see everything donated, revoke anytime (revocation removes from future exports and marks existing dataset rows for deletion).
- On donate: copy a de-identified record to `donations/{donationId}` with `status:"pending_review"` (doc 07).

## Kitchen / Re-cook Buttons for Users
- Become **"Request recook"** → either runs on the user's own key (doc 02) or is queued as a request for the owner.

## Compliance Notes
- Clear consent text + privacy policy update.
- Respect OpenAI terms: prefer human signals (tags, edits, choices, owner grades) as training targets; get a review before using Astra outputs to train a competing model.

## Acceptance Criteria
- [ ] Tagging works with no API key and costs nothing.
- [ ] Donation off by default; nothing leaves the user's space unless enabled.
- [ ] Revocation is honored in the next dataset export.
