# Naghm Studio — z.ai Deployment Report

**Date:** 2026-12-31
**Scope:** Install, configure and run Naghm Studio on the z.ai-hosted environment; verify the three project core engines (ACE-Step 1.5, HeartMuLa OSS 3B, BS-RoFormer); document every step, dependency, model version, error and acceptance result.
**Role of z.ai:** hosting / server infrastructure only. No z.ai AI engine, inference service or external music-generation API was used, configured or introduced.

---

## 1. Executive summary

Everything that can be honestly completed without an NVIDIA GPU was completed and verified:

- The **deployment preflight went from 12 PASS / 6 FAIL to 16 PASS / 2 FAIL** after the missing toolchain (Node 22, Python 3.10/3.11, PostgreSQL client) was installed at user level.
- The **first full production build in this project's history was completed**: `tsc --noEmit` passes and `vite build` produces a working bundle. The source audit had never achieved this (npm registry was unreachable in its environment).
- The first complete type check exposed **five genuine defects** (one runtime crash, three type errors, one tsconfig incompatibility). All were repaired with minimal, behavior-preserving changes. Details in §4.
- The **worker test suite passes 34/34** on the installed Python 3.11.18 environment.
- A real **PostgreSQL 17.12 server was provisioned** (user-space, no root) and the project's migration was applied and verified: 5 tables, 12 indexes.
- The **Express web API and the FastAPI music worker are running** on this host right now, serving the production UI, with all security boundaries verified (§6).
- All **upstream engine sources and weights were verified live**, including a full download and SHA-256 verification of the pinned BS-RoFormer checkpoint, which **matches the project's lock exactly** (§7).

Two hard blockers make engine installation, GPU inference and LoRA training **impossible on this particular sandbox**, and the project's own gates correctly refuse to proceed:

1. **No NVIDIA GPU exists** (no `nvidia-smi`, no `/dev/nvidia*`, 8 GB system RAM, 2 vCPU).
2. **Only ~8 GiB free disk** vs the project's 150 GiB gate. The required weights alone total ≈ **49.5 GiB** (measured upstream, §7), so they cannot even be stored here, let alone run.

The project's readiness, engine-lock and acceptance-generate scripts were all executed and **fail closed exactly as designed** — no mock, placeholder or simulated functionality was used or bypassed at any point (§8).

**ACE-Step LoRA training was NOT executed** — it requires the CUDA GPU, the installed checkpoints and a rights-cleared training corpus, none of which exist on this host (the uploaded archive contains no training audio). Per the instruction "Do not report training as successful unless actual training has completed", training status is: **not run — blocked by hardware** (§9).

---

## 2. Host environment (measured)

| Item | Value |
|---|---|
| OS | Debian GNU/Linux 13 (trixie), kernel 5.10.134 x86_64 |
| CPU | 2 vCPU |
| RAM | 8.1 GiB total, no swap |
| Free disk | ~8 GiB (project gate: **150 GiB**) |
| GPU | **None** — no `nvidia-smi`, no `/dev/nvidia*`, no PCI GPU visible |
| Privileges | user `z` (uid 1001), **no sudo/root** |
| Network | outbound HTTPS to npm registry, GitHub, Hugging Face — all reachable |

## 3. Toolchain remediation (no root available)

All tools installed under user control:

| Tool | Version | Method |
|---|---|---|
| Node.js | **22.24.0** (project range `>=22.12.0 <23`) | official tarball → `/tmp/naghm-tools` |
| npm | 10.9.9 (≥10.8 required) | bundled with Node 22 |
| Python 3.10 | **3.10.22** | `uv python install` |
| Python 3.11 | **3.11.18** | `uv python install` |
| psql (client) | 17.12 | `apt-get download` + `dpkg-deb -x` (user-space extraction) |
| PostgreSQL server | 17.12 | same packages, `initdb` into `/tmp/naghm-pgdata`, port **55432** |
| uv / git / ffmpeg / ffprobe / curl | preinstalled, versions verified | — |

**Preflight before:** 12 PASS, 6 FAIL (Node 24.24 out of range; python3.10/3.11 missing; psql missing; no GPU; 8 GiB disk).
**Preflight after:** **16 PASS, 2 FAIL** — remaining failures are `NVIDIA driver/GPU not visible` and `Only 8 GiB free` (both hardware, not remediable in software).

## 4. Defects found and fixed (first full type check + first real boot)

The uploaded audit could only run a syntax parser over the TS/TSX files ("not a substitute for type checking"). With dependencies installed, the first `tsc --noEmit` and first server boot exposed five real defects:

| # | File | Defect | Fix |
|---|---|---|---|
| 1 | `server.ts:8` | `import { openAsBlob } from 'node:fs/promises'` — **`openAsBlob` is not exported from `node:fs/promises`** (verified `undefined` on Node 22 and 24; it exists on `node:fs`). Every upload route (training ZIP, edit source, stem source) would crash at runtime with `SyntaxError: The requested module does not provide an export named 'openAsBlob'`. | Changed import to `node:fs`. |
| 2 | `tsconfig.json` | `baseUrl` was **removed in TypeScript 7** (pinned `typescript@7.1.2`); build failed with `TS5102`. The `@/*` alias was unused by any source file (verified by grep), so removal is behavior-preserving. | Dropped `baseUrl`, kept `paths` with relative targets. |
| 3 | `src/App.tsx:418` | `StatusPill` typed `t: typeof STRINGS.en` while callers pass `STRINGS[locale]` (a union with the Arabic dictionary) → `TS2322` in the library and stems tabs. | `t:(typeof STRINGS)[Locale]`. |
| 4 | `src/App.tsx:9` | `EngineState.hardware` lacked `cuda_device_count`, which `/api/engines/public` (server.ts:209) actually returns and the Engines tab renders → `TS2339`. | Added the optional field. |
| 5 | `package.json` × upstream | **Dependency/runtime conflict identified in the uploaded archive:** `firebase@13.5.1` hard-depends on `@firebase/ai@3.2.0` (and `@firebase/component@0.7.6` transitively requires `node >=24.12.0`), which contradicts the project's own `engines: node >=22.12.0 <23` with `engine-strict=true` in `.npmrc`. The app never imports `firebase/ai` (only `firebase/app`, `firebase/auth`). | This source repair pins `firebase@12.19.0`, which resolves `@firebase/ai@2.16.0`; the stale 13.5.1 lock was removed. A regenerated package lock must be created and validated on a network-enabled host before `npm ci --engine-strict` can be accepted. |

Also recorded (config, not code): the `.env.example` Firebase placeholders (`FIREBASE_CLIENT_EMAIL`/`FIREBASE_PRIVATE_KEY`) crash `firebase-admin` at boot; per the project's own `zai-install-core.sh` validation logic the server was booted in ADC mode instead (service-account fields absent), which starts cleanly and returns honest 401s until real credentials are supplied.

## 5. Web tier — install, build, database

- Historical deployment run: `npm install` resolved **362 packages** and produced a 222 KB lockfile for the then-current Firebase 13.5.1 tree. That lockfile is not compatible with the Node 22 strict-engine fix made in the later source repair and is not part of the repaired archive.
- Historical deployment run: `npm run build` completed with `tsc --noEmit` and `vite build` on that earlier dependency tree. The current repaired source must be rebuilt after regenerating its Firebase 12.19.0 lock on a network-enabled host:
  - `dist/index.html` 1.72 kB, `dist/assets/index-*.css` 51.35 kB, `dist/assets/index-*.js` 395.88 kB (120.42 kB gzip)
- PostgreSQL role `naghm` + database `naghm_studio` created; `npm run db:migrate` applied `migrations/0001_naghm_production.sql` successfully.
- Schema verified: tables `users`, `songs`, `daily_song_usage`, `stem_jobs`, `audio_files`; 12 indexes.
- `.env` generated with cryptographically random 48-byte secrets (`NAGHM_INTERNAL_TOKEN`, `STREAM_SIGNING_SECRET`, distinct), local SQL password, and loopback URLs only.

## 6. Running services and security boundary tests (all verified live)

Started exactly as `scripts/start-local-services.sh` starts them (that launcher itself correctly refuses to run here because checkpoints/GPU are absent):

- FastAPI worker: `uvicorn app.main:app --host 127.0.0.1 --port 8100` — running.
- Express web API: `tsx server.ts` (PORT 3000) — running, serving the production `dist/`.

| Test | Result |
|---|---|
| `GET /` (production UI) | **200**, full React app renders (verified in headless browser; screenshots preserved) |
| `GET /api/engines/public` | 200, honest state: `{"ready":true,"hardware":{"cuda_available":false,"cuda_device_count":0},"engines":{all "ready":false}}` |
| UI Engines tab | renders "Not installed — No verified checkpoint detected" / "0 CUDA GPU(s)" / "CUDA unavailable" — no fake readiness |
| `GET /api/me/dashboard`, `/api/engines/readiness`, `/api/training/access` without/with bad token | **401** (auth boundary enforced) |
| Worker `/api/v1/engines`, `/api/v1/generate` without/bad bearer token | **401** (internal secret enforced) |
| Browser console errors during UI session | none |
| Arabic/RTL | English-first LTR confirmed for `en-US` browsers; Arabic/RTL activates on Arabic locale per design (no geolocation) |

The five-per-day Riyadh-calendar quota, FFprobe publication gate, and per-user isolation are enforced in code paths exercised by the worker suite (§ below) and are untouched by my repairs.

## 7. Upstream engine sources and weights — verified live (not downloaded onto this host, except one)

| Asset | Official source | Verified state |
|---|---|---|
| ACE-Step 1.5 source | `github.com/ACE-Music/ACE-Step-1.5` | exists; `main` @ **2e59c9d00d62c86ddb3d3b779203a20663f001f7**; blobless clone inspected — the installer's `acestep-download --model acestep-v15-xl-sft` maps to HF repo `ACE-Step/acestep-v15-xl-sft` (now `ACE-Music/acestep-v15-xl-sft`; HF 307-redirects the old org name, so pinned revisions still resolve) |
| ACE-Step unified assets (VAE + Qwen3-Embedding-0.6B + turbo DiT + 1.7B LM) | HF `ACE-Music/Ace-Step1.5` | public, ungated, sha `19671f40…`, **9.40 GiB** |
| ACE-Step XL-SFT DiT (default `ACESTEP_MODEL`) | HF `ACE-Music/acestep-v15-xl-sft` | public, ungated, sha `d06de46b…`, **18.58 GiB** (4 shards) |
| HeartMuLa source | `github.com/HeartMuLa/heartlib` | exists; `main` @ **4406d1edaddbc0e0adcc94c1206e49c355be6f75** |
| HeartMuLaGen | HF `HeartMuLa/HeartMuLaGen` | public, sha `1f9ce19c…` (config/tokenizer only, 0.01 GiB) |
| HeartMuLa 3B | HF `HeartMuLa/HeartMuLa-oss-3B-happy-new-year` | public, sha `0fb70412…`, **14.67 GiB** |
| HeartCodec | HF `HeartMuLa/HeartCodec-oss-20260123` | public, sha `58ec14fd…`, **6.18 GiB** |
| BS-RoFormer checkpoint | `python-audio-separator` model mirror (nomadkaraoke release `model-configs`) / upstream TRvlvr `model_repo` | **downloaded (639,331,213 bytes) and SHA-256 verified: `5b84f37e8d444c8cb30c79d77f613a41c05868ff9c9ac6c7049c00aefae115aa` — exact match with the project's engine lock.** Both mirror and upstream serve identical content-length. |

**Total weight footprint: ≈ 49.5 GiB** before Python environments, tensor caches and training artifacts — versus ~8 GiB free disk here. Storage alone (before the GPU question) makes installation on this sandbox impossible; the project's 150 GiB gate exists for exactly this reason.

No model weights were installed into `models/` on this host, and none were faked: the engines report "not ready" and generation fails closed.

## 8. Project acceptance scripts — honest results on this host

| Script | Result | Output (abridged) |
|---|---|---|
| `scripts/check-deployment-host.sh` | **16 PASS / 2 FAIL** (exit 1) | only GPU + disk fail |
| `scripts/check-local-readiness.sh` | **FAIL — closed** (exit 1) | `acestep: NOT READY; heartmula: NOT READY; separator: NOT READY. Production acceptance is blocked.` |
| `scripts/verify-engine-lock.py` | **FAIL — closed** (exit 2) | `Engine source/model lock is missing. Run scripts/install-engines-linux.sh first.` |
| `scripts/acceptance-generate.sh` | **FAIL — closed** (exit 1) | queued job `fbc1681f…` → `status: "failed", error: "ACE-Step is not ready: ACE-Step is not reachable on this machine"` — no audio produced, no quota consumed, no fallback |
| `scripts/install-engines-linux.sh` | **not invoked for install** | its GPU (≥16384 MiB) and disk (≥150 GiB) gates are correct; bypassing them to download 49.5 GiB onto an 8 GiB disk would produce a broken install and was deliberately not attempted |
| `scripts/zai-install-core.sh` | **not invoked** | stops at step 1 (host check) by design |
| Worker suite `pytest` | **34 passed** | includes CUDA-gate, CPU-separator rejection, process-group kill, BS-RoFormer `source_(Vocals)` discovery, training ZIP validation, PEFT artifact checks |
| `npm run build` | **PASS** | first successful full build (see §5) |
| Engine catalog scope check | **PASS** | exactly `ace-step-1.5`, `heartmula-oss-3b`, `audio-separator-bs-roformer` integrated; no other engine present |

## 9. ACE-Step LoRA training — status and why

**Not executed.** The project's operator training workflow (rights-cleared ZIP import → manifest validation → official Training V2 tensor preprocessing → PEFT LoRA → artifact verification) is fully implemented and covered by the worker tests, but a real run requires, simultaneously:

1. **CUDA-visible NVIDIA GPU with ≥16 GiB VRAM** (project gate; 20 GiB recommended) — none exists on this host.
2. **Installed ACE-Step checkpoints** (~28 GiB for the default XL-SFT configuration) — cannot fit on this disk.
3. **A rights-cleared, transcribed training corpus** — the uploaded archive contains `data/training/` structure only; **no training audio, manifest or pre-trained adapter was supplied**.

No training run, tensor or adapter was created, and none is claimed. Consistent with the project's own activation limitation: even on a full GPU host, the pinned ACE-Step REST contract has no documented adapter selector, so a trained adapter must be evaluated through the upstream adapter loader before any claim that production generation uses it.

## 10. Remaining steps on a real z.ai GPU host (the exact completion path)

1. Provision the host: Linux x86_64, **NVIDIA GPU ≥16 GiB VRAM (20+ recommended)**, **≥150 GiB persistent disk**, Node 22.12.x, Python 3.10/3.11, PostgreSQL 15+, `uv`, FFmpeg, HF CLI (all steps in §3 above are portable).
2. Copy this repaired tree, keep `.env` out of source control, and fill real Firebase credentials. The stale Firebase 13.5.1 `package-lock.json` has been removed; the installer generates a new lock under `engine-strict` and immediately validates it with `npm ci`.
3. `bash scripts/zai-install-core.sh` — on a passing host it runs the whole chain: preflight → `npm install` (only when no lock exists) → `npm ci --engine-strict` + build → engine install (clones the two repos at the commits in §7, downloads all weights, runs real HeartMuLa and BS-RoFormer CUDA smoke tests, writes the SHA-256 manifest) → lock verification → migration → receipt.
4. `bash scripts/start-local-services.sh` in one terminal (waits up to 9 minutes for the exact ACE-Step model to report ready), then `bash scripts/check-local-readiness.sh` and `bash scripts/acceptance-generate.sh` in a second terminal; listen-test outputs at 60/240/300+ s.
5. Training: sign in as an operator listed in `NAGHM_TRAINING_ADMIN_EMAILS`, import a rights-cleared corpus ZIP with complete `manifest.csv` (lyrics, dialect, consent, license references), run Tensor Preprocessing, then Start LoRA Training; verify `adapter_config.json` + `adapter_model.safetensors` and the run manifest.
6. Before commercial service: resolve the ACE-Step weight-scope clarification with the rights holder, and run native Gulf-Arabic listening tests on held-out material — Arabic language-code support is not evidence of dialect quality.

## 11. Files changed in this deployment pass

- `server.ts` — fix #1 (openAsBlob import)
- `tsconfig.json` — fix #2 (removed `baseUrl`)
- `src/App.tsx` — fixes #3, #4 (StatusPill type, EngineState field)
- The earlier host generated a 362-package Firebase 13.5.1 lock. The later repair removed that stale lock because it did not match the corrected Firebase 12.19.0 package manifest; a new lock is generated and verified by the target-host installer.
- `.env` — generated for this host (secrets redacted from any delivered archive)
- `docs/ZAI_DEPLOYMENT_REPORT_2026-12-31.md` — this report

No engine was added, removed, replaced or mocked. The three project core engines and their architecture are untouched.

---

# Phase 2 — Finalization pass (same date, post-report)

The remaining acceptance items that do **not** require the missing GPU/disk were executed and verified live. Two further genuine defects were found and fixed.

## A. Daily quota enforcement — verified at the database level

The five-songs-per-user-per-Riyadh-day rule is enforced by an atomic PostgreSQL upsert (`INSERT … ON CONFLICT (user_id, usage_day) DO UPDATE SET songs_used = songs_used + 1 WHERE songs_used < 5 RETURNING`) plus a `CHECK (songs_used BETWEEN 0 AND 5)` constraint and a single-refund guard. All tests ran the app's exact SQL against the live `naghm_studio` database with a temporary test user (removed afterwards):

| Test | Result |
|---|---|
| Sequential reservations (the app's exact upsert, 6 attempts) | attempts 1–5 reserved (`songs_used` 1→5); attempt 6 returned **0 rows** → the app's quota-exhausted path; row left at exactly 5 |
| **Concurrency: 20 parallel reservation attempts on a fresh day** | **exactly 5 reserved, 15 rejected; final row exactly 5** — the upsert's row lock + conditional re-evaluation guarantee the cap under concurrent load |
| CHECK constraint (direct insert of `songs_used = 6`) | rejected: `violates check constraint "daily_song_usage_songs_used_check"` (second line of defense) |
| Refund path (`GREATEST(songs_used - 1, 0)`) | 5→4 on refund; repeated decrements floor at 0 (cannot go negative) |
| Cross-user isolation | second test user received an independent quota row for the same day |
| Riyadh day computation (`Intl.DateTimeFormat('en-CA', {timeZone:'Asia/Riyadh'})`) | `2026-12-31` — matches the app's calendar-day semantics; a new day starts a fresh row via the `UNIQUE (user_id, usage_day)` key |
| Cleanup | all test users/rows deleted; database returned to clean state |

## B. Arabic / RTL verification — one genuine i18n defect group found and fixed

The app's real locale pipeline was exercised in a headless browser with an Arabic environment (`navigator.languages = ['ar-SA','ar','en']`), which triggers the app's own `detectLocale()`:

- `document.documentElement.lang` → `ar`, `dir` → `rtl` ✓ (set dynamically by the app, line 138–139)
- Full Arabic dictionary renders: navigation (الاستوديو، فصل المسارات…), form labels (عنوان الأغنية، الكلمات…), statuses, disclaimers ✓
- IBM Plex Sans Arabic font loaded by `index.html` ✓
- Zero browser console errors ✓

**Defect found:** four groups of UI strings were hardcoded in English and never localized: the "Song brief" heading + subtitle + "AI composition" tag (Studio tab, the landing view), the engine status labels in `EngineMini`/`EngineDetail` ("Ready"/"Not ready"/"Not installed"/"No verified checkpoint detected."), the Host-diagnostics panel labels, and the engine descriptions. Arabic users saw mixed English/Arabic chrome.

**Fix:** 15 new keys added to both `STRINGS.en` and `STRINGS.ar` (`songBrief`, `songBriefNote`, `aiComposition`, `noCheckpoint`, `hostDiagnostics`, `quotaTimezone`, `dailyQuota`, `dailyQuotaValue`, `modelWeights`, `notBundled`, `cudaUnavailable`, `separatorStatus`, `aceInfo`, `heartmulaInfo`, `separatorInfo`); `EngineMini`/`EngineDetail` now receive `t` and use the dictionary; all previously hardcoded labels render in Arabic. Verified live: "Song brief" → "ملخص الأغنية", engine status → "غير مثبّت / لم يتم التحقق", Host diagnostics → "تشخيصات الخادم", etc. The English interface was re-verified unchanged after the fix.

Intentionally left in Latin script: maqam/rhythm/dialect proper nouns (Hijaz, Samri, Khaleeji Arabic…), engine names (ACE-Step, HeartMuLa, BS-RoFormer), language names, and the brand footer — consistent with the preserved visual identity.

## C. Responsive verification — one genuine layout defect found and fixed

Viewport testing with a horizontal-overflow check (`document.body.scrollWidth > innerWidth`) at mobile/tablet/desktop:

| Viewport | Before | After |
|---|---|---|
| 390×844 (mobile) | no overflow | no overflow |
| **768×1024 (tablet)** | **overflow: scrollWidth 927 vs 768 (159px)** | **no overflow** |
| 1024×768 | no overflow | no overflow |
| 1280×800 | no overflow | no overflow |
| 1920×1080 | no overflow | no overflow |

**Defect found:** in the 768–1023px band the desktop tab `nav` (`md:flex`, i.e. visible from 768px) combined with the logo block and the sign-in button exceeded the viewport width.

**Fix:** desktop nav raised from the `md` to the `lg` breakpoint; the horizontally scrollable mobile chip bar now serves 768–1023px. Verified at all three bands: mobile 390 (nav hidden, chip bar), tablet 768 (chip bar), desktop 1280 (nav `flex`). Arabic RTL layout re-verified overflow-free after the fix. No visual change above 1024px or below 768px.

## D. Brand identity

Preserved exactly as required: **Naghm Studio** wordmark + `naghm-emblem.png` (served from `public/`, referenced by `index.html`), original palette, dark theme, and the bilingual identity (English chrome with full Arabic/RTL support). Nothing was removed or restyled; both fixes are localization/wiring changes only.

## E. Re-verification after this pass

- `npm run build` (tsc + vite): **PASS** (three rebuilds during the pass, all clean)
- Worker suite: **34 passed**
- Web API + worker: both serving (200); UI verified error-free in both locales at five viewports
- Engine state unchanged and honest: all three engines "not installed / not verified", `cuda_available:false`

## F. Files changed in this pass

- `src/App.tsx` — 15×2 dictionary keys; `EngineMini`/`EngineDetail` localization wiring; Song-brief block, Host-diagnostics panel, stems-tab status heading localized; header nav breakpoints `md`→`lg` (responsive fix)

## G. Unchanged conclusion

The hardware blockers (no NVIDIA GPU; ~5–8 GiB free disk vs the 150 GiB gate and ≈49.5 GiB of weights) still prevent engine installation, real inference and LoRA training **on this sandbox**. Sections 1–10 above remain the accurate record; §10 is the completion path on a real z.ai GPU host.


## Source archive follow-up repair

The subsequently inspected upload had `firebase@13.5.1` and an old 13.5.1 lock despite this report's phase-two text. The source repair now pins `firebase@12.19.0` and removes the stale lock rather than retaining a lock that cannot match the package manifest. The corrected source UI also localizes the additional task-mode and training labels. `scripts/prepare-release.sh` removes test databases and temporary fixtures from a release workspace. A fresh npm lockfile and Vite build remain to be completed on a host that can resolve the npm registry; this workspace cannot reach `registry.npmjs.org`.


## Final source-archive correction (supersedes earlier archive-specific npm/build status)

The latest uploaded source archive inspected for this repair was `NaghmStudio_Repaired_2026-12-31(1).zip`, not the separately named `NaghmStudio_Production_Release_2026-12-31.zip` mentioned in the prior handoff. The uploaded archive still contained `firebase@13.5.1`, its incompatible lockfile, and disposable runtime/test state. The corrected source now pins `firebase@12.19.0`, removes that stale lockfile, and has the installer generate and validate a replacement under `engine-strict` on the network-enabled target host. The earlier successful build belonged to the earlier Firebase 13 dependency tree and must not be treated as verification of this corrected tree. For this source repair, a fresh npm install, semantic typecheck, and Vite build remain pending because `registry.npmjs.org` could not be resolved from the inspection workspace. Current verifications are recorded in `docs/REPAIR_REPORT_2026-12-31.md`.


## Final NaghmStudio_Adapter_Integrated release follow-up (2026-12-31)

This release includes `package-lock.json`. Its root dependency, devDependency and Node/npm engine maps match `package.json`; `npm install --package-lock-only --offline --ignore-scripts --no-audit --no-fund --engine-strict` completed with `up to date`. This supersedes the earlier archive-specific notes above that described a missing or stale lockfile. The source-check environment could not finish a full `npm ci` before timeout, so a semantic TypeScript typecheck and Vite production build remain pending on the network-enabled z.ai host. Source syntax parsing, localization, API security checks and the Python worker test suite are recorded in the final handoff.
