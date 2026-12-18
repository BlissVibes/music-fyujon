# Benchmarking Gemini vs. ChatGPT in Music Fyujon

Music Fyujon is built so you can compare **Gemini** and your **ChatGPT subscription** head-to-head on the exact same songs, stems, analysis data, and audio/video render engine.

---

## How to Loop In Your ChatGPT Subscription

A ChatGPT consumer subscription (Plus / Pro / Team) is billed separately from OpenAI's raw REST API (`OPENAI_API_KEY`). You have **three ways** to plug it into Music Fyujon:

### Option 1 (Recommended — Automated, Uses Your ChatGPT Subscription Directly): OpenAI Codex CLI
`codex-cli` (`0.179.0`) is already installed on this machine and supports signing in directly with your ChatGPT subscription via browser OAuth (no separate API billing needed).

1. Authenticate once in PowerShell:
   ```powershell
   codex login
   ```
2. Verify login status:
   ```powershell
   codex login status
   ```
3. Once authenticated, Music Fyujon can invoke ChatGPT/Codex headlessly (`codex exec ...`) with the exact same Song Analysis Packet and schema prompt as Gemini, automatically writing `arrangements/chatgpt_v1.json` alongside `arrangements/gemini_v1.json`.

### Option 2 (Zero Setup / Works with ChatGPT Web App): Prompt Packet Export/Import
- Music Fyujon generates a single self-contained prompt file (`projects/<name>/prompts/brief_v1.md`) containing the song analysis, stem inventory, your pinned moments, and the JSON schema.
- Paste it into ChatGPT Web (with your preferred model), save the JSON response as `projects/<name>/arrangements/chatgpt_v1.json`, and Music Fyujon renders & loads it into the live mixer automatically.

### Option 3 (Direct API): OpenAI API Key
- If you later want direct programmatic API calls outside your ChatGPT subscription, add `OPENAI_API_KEY` (and optionally `GEMINI_API_KEY`) to `.env`.

---

## Fair Blind A/B Testing Protocol

To test musical arrangement skill rather than audio-processing differences:

1. **Identical Inputs**: Both Gemini and ChatGPT receive the exact same `analysis.json` (BPM, Camelot key, beatgrid, section boundaries, vocal activity windows, energy curves, and available stems) plus your creative direction.
2. **Identical Output Contract**: Both must output valid JSON matching `schemas/arrangement.schema.json`.
3. **Identical Audio Engine**: The exact same time-stretcher, pitch-shifter, stem mixer, and mastering chain renders both arrangements.
4. **Blind Audition Mode**: The live web mixer can shuffle them as **Mix A** and **Mix B** so you judge smoothness, energy flow, hook overlays, and musicality before revealing which model made which mix!
5. **Iterative Refinement Test**: Give both models the exact same round-2 feedback (e.g., *"keep the vocal loop at bar 33, drop the drums out for 2 beats before bar 49, and bring Song B's chorus in earlier"*) to compare how well each model iterates.
