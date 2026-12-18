# Music Fyujon — Multi-User Roadmap Index

Planned features for turning Music Fyujon from a single-user local studio into a multi-user platform. Build in this order; each doc lists dependencies, data model, API, UI, and acceptance criteria.

| # | Doc | Summary | Depends on |
|---|-----|---------|-----------|
| 01 | [Firebase Accounts](01_FIREBASE_ACCOUNTS.md) | Google + Email/Password login, private per-user projects | — |
| 02 | [Bring-Your-Own Astra Key](02_BYO_ASTRA_KEY.md) | Users supply their own OpenAI key; Astra used ONLY for timeline layout | 01 |
| 03 | [Astra Token Reduction](03_ASTRA_TOKEN_REDUCTION.md) | Shrink per-mix prompt ~4–5k → ~1.5–2.5k tokens | — |
| 04 | [Share / Fork / Propose / Merge](04_SHARE_FORK_MERGE.md) | Git-like remix sharing with credit | 01 |
| 05 | [Crowdsourced Cherry-Pick Merge](05_CROWDSOURCE_CHERRY_PICK.md) | Pull best sections from many forks into one song | 04 |
| 06 | [Training Tags & Donation](06_TRAINING_TAGS_AND_DONATION.md) | Tag-only training for users, opt-in data donation | 01 |
| 07 | [Admin Review & Dataset Export](07_ADMIN_REVIEW_AND_DATASET.md) | Owner reviews donations, builds global dataset | 06 |
| 08 | [Personal User Model](08_PERSONAL_USER_MODEL.md) | Per-user taste profile learned via the user's own key | 02, 06 |
| 09 | [GPU Job Queue & Hosting](09_GPU_JOB_QUEUE_AND_HOSTING.md) | Web on Firebase/Vercel, Demucs/render on GPU worker | 01 |

## Guiding Principles
1. **Isolation first** — one user's work can never bleed into another's. Every read/write is scoped by `uid` and enforced by Firestore/Storage security rules, not just client code.
2. **Astra = timeline layout only** — the only paid LLM call is `analysis.json → arrangement.json`. Separation, analysis, scoring, hill-climb, render, Rave.dj import stay local/zero-token.
3. **Astra and Gemini stay separate** — no cross-edits of `chatgpt_vN.json` / `gemini_vN.json` (thesis benchmark).
4. **Everything logged** — every edit, save, merge, donation, and AI call is logged (see `src/logger.py`).
5. **Consent by default-off** — data donation is opt-in, revocable, and reviewed before use.
