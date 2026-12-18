# 09 — GPU Job Queue & Hosting

## Problem
Vercel / Firebase Hosting can serve the web app and APIs but cannot run Demucs stem separation, Rubber Band stretching, or full renders (GPU, long-running, large files).

## Architecture
```
Browser ──► Web app (Firebase Hosting or Vercel) ──► Firestore (projects, jobs) ──► Storage (audio)
                                                        ▲
                                     GPU worker (owner's RTX 3090 Ti PC, later cloud GPU)
                                     polls jobs → yt-dlp/ingest → Demucs → analyze → render → uploads
```

## Jobs
```
jobs/{jobId}
  uid, projectId, type: "ingest"|"separate"|"analyze"|"render"|"rave_import"|"astra_arrange",
  params{}, status: "queued"|"running"|"done"|"error", progress, logTail, createdAt, startedAt, finishedAt
```
- Worker: `src/worker.py` (Admin SDK), claims jobs transactionally, writes outputs to `users/{uid}/projects/{pid}/...` only.
- Fair-share scheduling per uid; per-user daily limits.
- Completed stems/renders become read-only snippets the user edits on the timeline.
- `astra_arrange` jobs run with the **user's** key (doc 02); owner key never used for other users.

## Hosting Options
| Piece | Option |
|---|---|
| Static web | Firebase Hosting or Vercel |
| API | Cloud Run (FastAPI container) or Vercel serverless for light routes |
| GPU | Owner PC worker now; RunPod/Modal/GCP L4 later |

## Costs & Limits
- Store web-quality MP3 stems in Storage (not WAV) to cut cost; keep WAV on worker cache.
- Quotas per user (songs/day, minutes of audio, storage GB).

## Acceptance Criteria
- [ ] A user's queued job only ever reads/writes that user's space.
- [ ] Web stays usable when the GPU worker is offline (jobs wait in queue).
- [ ] Job progress + logs visible to the user.
