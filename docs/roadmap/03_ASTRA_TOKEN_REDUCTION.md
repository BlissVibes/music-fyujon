# 03 — Astra Token Reduction

## Already Done
| Step | Prompt size |
|---|---|
| Original (`--iterate-from`, full analysis + schema + playbook) | ~152.5 KB |
| Compact analysis, stripped schema descriptions, external-stems table | ~26.7 KB (~6.8k tok) |
| `COMPACT_ASTRA_PLAYBOOK` (default for chatgpt) | **15.5–17.9 KB (~4.0–4.6k tok, −38%)** |
| Optional `--use-output-schema` (schema out of prompt) | 10.3 KB (~2.6k tok) — currently rejected by Codex |

## Planned Reductions (target ~1.5–2.5k input tokens)
1. **Schema via structured outputs, not prompt (−~6 KB).**
   Make `arrangement.schema.json` strict-compatible: `additionalProperties:false` on every object, all props listed in `required` (optional → nullable), remove `anyOf` with mixed types (`loop_roll_division`). Ship a separate `arrangement.strict.schema.json` for the API.
2. **Leaner analysis (−3–4 KB).**
   Per track keep only: bpm, key/camelot, duration, sections `[name,start,end,energy]`, 8-bar anchors (not 4), vocal windows merged & rounded to 0.1 s, stem availability. Drop duplicated fields, per-bar arrays, 3-decimal floats.
3. **Stable cacheable prefix.**
   Put rules + schema-free contract first and byte-identical every call so OpenAI prompt caching bills them at the cached rate; variable song data last.
4. **Compact output format (output tokens cost most).**
   Ask for a short-key clip format (`[tid,stem,tb,dur,ss,se,gain,fi,fo]` + sparse extras); expand to full schema locally. Omit default values.
5. **Local repair instead of re-calls.**
   Validation errors / minor seams fixed by `src/hill_climb.py` + validator auto-fixes; never retry Astra for fixable issues.
6. **Region-only re-cooks.**
   Re-cook sends only the selected bars ± 4 bars context and gets back only those clips.
7. **Effort defaults.**
   `medium` default; `high` opt-in with a cost warning.
8. **Learned habits budget.**
   Cap injected user-edit habits / taste profile at ~300 tokens.

## Measurement
- Log input / cached / output tokens per call (doc 02 logging) and track median per mix in `logs/pipeline.jsonl`.
- A/B: run 3 projects at old vs new prompt; require Math score not to drop more than 0.2 and zero schema failures.

## Acceptance Criteria
- [ ] Median input ≤ 2.5k tokens, output ≤ 3k tokens per full mix.
- [ ] Re-cook median ≤ 1k input tokens.
- [ ] No regression in Math score / continuity on benchmark projects.
