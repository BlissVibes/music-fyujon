# 04 — Share / Fork / Propose / Merge (Git-like Remixing)

## Goal
Share a project so others can remix it in their **own private copy**, then send changes back for the owner to accept as a new credited version. Nobody can modify another user's project directly.

## Flow
1. **Share** — Owner publishes a read-only snapshot → `shares/{shareId}` (link, visibility: public / link-only / invited uids).
2. **Fork** — Recipient clicks "Remix this" → copy into `users/{theirUid}/projects/{newId}` with `forkedFrom{shareId, ownerUid, version}`. Audio is referenced from the owner's share (read-only) or re-processed in the forker's account.
3. **Edit** — Forker edits privately (normal autosave/history).
4. **Propose** — Forker sends a proposal: `shares/{shareId}/proposals/{pid}` with their arrangement version, message, and auto-generated diff (`src/edit_tracker.py`).
5. **Review** — Owner sees proposal list with diff summary + A/B playback (owner's current vs proposal).
6. **Merge** — Owner accepts all or part (doc 05) → new version in the owner's project with `credits[]` updated. Rejects are logged with optional note.
7. **Sync** — Forker can "pull latest" from the share to rebase their fork on the owner's new version.

## Data Model
```
shares/{shareId}
  ownerUid, projectId, version, visibility, allowedUids[], title, createdAt
  snapshot: {arrangement, tracks, analysisLite}   (or Storage path)
shares/{shareId}/proposals/{pid}
  fromUid, fromName, baseVersion, arrangement, diff{summary_bullets[], clip_changes[]},
  message, status ("open"|"merged"|"partial"|"rejected"), createdAt, decidedAt
versions/{n}.credits[] = [{uid, name, role:"remix"|"section", bars:[s,e]?, proposalId}]
```

## Rules
- Only owner can update/delete a share or change proposal status.
- Anyone with share access can create a proposal containing only their own `fromUid`.
- Forks live entirely under the forker's `uid`.

## UI
- Project menu: **Share…** (copy link, visibility), **Proposals (n)** badge.
- Shared page: play snapshot, credits, **Remix this** button.
- Fork banner: "Forked from @owner v3 · Pull latest · Propose changes".
- Proposal review: diff list, A/B toggle, Accept / Take sections / Reject.

## Logging
Every share, fork, proposal, merge, reject → `timeline` log with uids.

## Acceptance Criteria
- [ ] Forker edits never modify owner's data (rules tests).
- [ ] Merged version shows contributor credit; history allows rollback.
- [ ] Owner can revoke a share; existing forks keep their private copies.
