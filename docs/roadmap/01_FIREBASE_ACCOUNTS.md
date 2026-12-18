# 01 — Firebase Accounts (Google + Email/Password)

## Goal
Every user signs in and gets a fully private workspace of projects, mixes, tags, and audio. No user can read or write another user's data unless it is explicitly shared (see doc 04).

## Sign-in Methods (both required)
- **Google Sign-In** (`GoogleAuthProvider`, popup with redirect fallback for mobile).
- **Email/Password** with:
  - Email verification required before cloud saves (`sendEmailVerification`).
  - Password reset (`sendPasswordResetEmail`).
  - Account linking: if an email already exists via Google, link credentials instead of creating a duplicate (`linkWithCredential`).
- Optional later: anonymous guest mode that can be upgraded to a real account.

## Setup Checklist (owner)
1. Firebase Console → create/choose project.
2. Authentication → enable **Google** and **Email/Password**.
3. Firestore (production mode) + Storage.
4. Project settings → Web app → copy `firebaseConfig` into `web/firebase-config.js` (public, safe to commit).
5. Service account JSON → save locally outside repo (e.g. `C:\secrets\fyujon-admin.json`), set env `FIREBASE_ADMIN_CREDENTIALS` to its path. **Never commit or paste it in chat.**
6. Add authorized domains (localhost, Vercel/Firebase Hosting domain).

## Data Model (Firestore)
```
users/{uid}
  displayName, email, photoURL, createdAt, plan, settings{}
users/{uid}/projects/{projectId}
  name, slug, tracks[], createdAt, updatedAt, forkedFrom?{shareId, ownerUid, version}
users/{uid}/projects/{projectId}/arrangements/{mixId}
  provider ("chatgpt"|"gemini"|"human"|"hybrid"), label, currentVersion, updatedAt
users/{uid}/projects/{projectId}/arrangements/{mixId}/versions/{n}
  arrangement (JSON), createdAt, author{uid,name}, message, credits[], parentVersion
users/{uid}/projects/{projectId}/training/{docId}     ← tags (doc 06)
users/{uid}/logs/{autoId}                            ← mirrored timeline events
```
Large arrangements (>800 KB) are stored in Storage and referenced by path.

## Storage Layout
```
users/{uid}/projects/{projectId}/media/<track>.wav|mp3
users/{uid}/projects/{projectId}/stems/<track>/<stem>.mp3   (web-quality)
users/{uid}/projects/{projectId}/renders/<mix>.mp3
```

## Security Rules (sketch)
```js
// firestore.rules
match /users/{uid}/{document=**} {
  allow read, write: if request.auth != null && request.auth.uid == uid;
}
match /shares/{shareId} {
  allow read: if resource.data.visibility == "public" || request.auth.uid in resource.data.allowedUids;
  allow create: if request.auth.uid == request.resource.data.ownerUid;
  allow update, delete: if request.auth.uid == resource.data.ownerUid;
}
// storage.rules
match /users/{uid}/{allPaths=**} {
  allow read, write: if request.auth != null && request.auth.uid == uid;
}
```

## Backend (`src/api.py`)
- New dependency: `firebase-admin`.
- `src/auth.py`: `verify_firebase_token(request) -> uid` reading `Authorization: Bearer <idToken>`.
- All `/api/projects/*` routes require `uid` and resolve paths under that user. Local mode (`FYUJON_LOCAL_MODE=1`) keeps today's filesystem behavior for the owner.
- Logs include `uid` on every event.

## Frontend (`web/`)
- `web/auth.js`: Firebase JS SDK (modular v10+), login modal (Google button + email/password form + reset link), avatar menu, sign-out.
- Attach ID token to every `fetch` (refresh via `getIdToken()`).
- Project picker lists only `users/{uid}/projects`.
- Local drafts keyed by `uid` (`fyujon:{uid}:draft:...`) so shared computers don't mix users.

## Migration
- One-time script `scripts/migrate_local_to_firebase.py --uid <owner>` uploads existing `projects/*` (JSON + web MP3s) into the owner's account.

## Acceptance Criteria
- [ ] Can sign up/in with Google and with email/password; email users must verify.
- [ ] Same email via both methods resolves to one account.
- [ ] User A cannot list/read/write User B's projects (rules unit tests via Firebase emulator).
- [ ] All saves/autosaves go to the signed-in user's space; signing out clears in-memory state.
- [ ] Owner's existing projects migrated intact.
