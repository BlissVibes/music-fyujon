# 05 — Crowdsourced Cherry-Pick Merge

## Goal
Let the owner build the best version of one song by pulling favorite **sections** from many contributors' forks/proposals, with credit for each section.

## UX
- **Compare view:** owner's mix on top; up to N contributor versions stacked beneath, bar-aligned, each with its own mute/solo and A/B audition.
- **Select & Take:** drag a bar range on any contributor lane → **Take this section** → replaces the owner's clips in that range with the contributor's clips.
- **Auto-blend edges:** on take, run local seam smoothing (equal-power crossfades, 2–4 bar overlap search, hill-climb on boundary) — zero tokens. Optional "Astra smooth seam" (region re-cook on the owner's key).
- **Credits strip:** song timeline shows colored bands per contributor; credits list e.g. `@ana — bars 33–48`, `@leo — bars 65–80`.

## Mechanics
- Range replace: remove owner clips fully inside `[s,e]`, trim overlapping clips at edges, insert contributor clips clipped to range, keep `sub_lane` stacking.
- Track/stem mapping by `track_id` + `stem` (case-insensitive); warn if contributor used a track the owner doesn't have.
- Each take = one undo step + a new version with `credits[]` entry `{uid, proposalId, bars:[s,e]}`.

## Training Value
Every take/skip is a preference pair: (owner's section, contributor's section, chosen). Saved to `users/{owner}/training/preferences` and eligible for donation (doc 06).

## Acceptance Criteria
- [ ] Taking a section changes only that bar range.
- [ ] Seams after take have 0 hard dropouts per `src/scoring.py` continuity.
- [ ] Credits persist across versions and appear on the shared page.
