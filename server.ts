import 'dotenv/config';
import express, { type NextFunction, type Request, type Response } from 'express';
import crypto from 'node:crypto';
import os from 'node:os';
import { Readable } from 'node:stream';
import path from 'node:path';
import fs from 'node:fs';
import { openAsBlob } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import multer from 'multer';
import { z } from 'zod';
import { and, desc, eq, sql } from 'drizzle-orm';
import { db } from './src/db/index.ts';
import { audioFiles, dailySongUsage, songs, stemJobs } from './src/db/schema.ts';
import { getOrCreateUser } from './src/db/users.ts';
import { requireAuth, type AuthRequest } from './src/middleware/auth.ts';
import { security } from './src/middleware/security.ts';
import { signSongAudioToken, verifySongAudioToken } from './src/lib/streamSigner.ts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env['PORT'] || 3000);
const isProduction = process.env['NODE_ENV'] === 'production';
const WORKER_URL = (process.env['MUSIC_WORKER_URL'] || 'http://127.0.0.1:8100').replace(/\/$/, '');
const INTERNAL_TOKEN = process.env['NAGHM_INTERNAL_TOKEN'] || '';
const STORAGE = path.resolve(process.env['NAGHM_STORAGE'] || path.join(__dirname, 'storage'));
const AUDIO_DIR = path.join(STORAGE, 'uploads');
const TEMP_UPLOAD_DIR = path.join(STORAGE, 'tmp-uploads');
fs.mkdirSync(AUDIO_DIR, { recursive: true, mode: 0o700 });
fs.mkdirSync(TEMP_UPLOAD_DIR, { recursive: true, mode: 0o700 });
fs.chmodSync(AUDIO_DIR, 0o700);
fs.chmodSync(TEMP_UPLOAD_DIR, 0o700);
const upload = multer({
  storage: multer.diskStorage({
    destination: (_req, _file, callback) => callback(null, TEMP_UPLOAD_DIR),
    filename: (_req, file, callback) => {
      const ext = path.extname(file.originalname).toLowerCase();
      const allowed = new Set(['.wav', '.mp3', '.flac', '.ogg', '.m4a', '.aac', '.opus']);
      callback(null, `${crypto.randomUUID()}${allowed.has(ext) ? ext : '.upload'}`);
    },
  }),
  limits: { fileSize: 200 * 1024 * 1024, files: 1 },
});
const trainingUpload = multer({
  storage: multer.diskStorage({
    destination: (_req, _file, callback) => callback(null, TEMP_UPLOAD_DIR),
    filename: (_req, _file, callback) => callback(null, `${crypto.randomUUID()}.zip`),
  }),
  limits: { fileSize: Number(process.env['NAGHM_MAX_TRAINING_ARCHIVE_BYTES'] || 8 * 1024 * 1024 * 1024), files: 1 },
});
function cleanupTemporaryUpload(req: Request, res: Response, next: NextFunction): void {
  const file = (req as Request & { file?: Express.Multer.File }).file;
  if (file?.path) {
    const cleanup = () => fs.rm(file.path, { force: true }, () => undefined);
    res.once('finish', cleanup);
    res.once('close', cleanup);
  }
  next();
}
const LIMIT_PER_DAY = 5;
const WORKER_HEADERS = { Authorization: `Bearer ${INTERNAL_TOKEN}` };

function riyadhDay(): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Riyadh', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date());
  const values = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return `${values.year}-${values.month}-${values.day}`;
}

async function workerRequest(route: string, init: RequestInit = {}, timeoutMs = 20_000): Promise<globalThis.Response> {
  if (!INTERNAL_TOKEN) throw new Error('NAGHM_INTERNAL_TOKEN is not configured.');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(`${WORKER_URL}${route}`, {
      ...init,
      headers: { ...WORKER_HEADERS, ...(init.headers || {}) },
      redirect: 'manual',
      signal: controller.signal,
    });
  } finally {
    clearTimeout(timer);
  }
}

function trainingAdminAllowed(req: AuthRequest): boolean {
  const configured = (process.env['NAGHM_TRAINING_ADMIN_EMAILS'] || '').split(',')
    .map((value) => value.trim().toLowerCase()).filter(Boolean);
  const email = String(req.user?.email || '').trim().toLowerCase();
  return configured.length > 0 && Boolean(email) && req.user?.email_verified === true && configured.includes(email);
}

function requireTrainingAdmin(req: AuthRequest, res: Response): boolean {
  if (trainingAdminAllowed(req)) return true;
  res.status(403).json({ error: 'Training administration is restricted to verified operator accounts configured in NAGHM_TRAINING_ADMIN_EMAILS.' });
  return false;
}

/**
 * Apply the operator authorization gate before Multer writes a potentially
 * multi-gigabyte training archive to disk. Checking authorization inside the
 * route handler is too late because route middleware has already consumed the
 * upload by then.
 */
function requireTrainingAdminMiddleware(req: AuthRequest, res: Response, next: NextFunction): void {
  if (!requireTrainingAdmin(req, res)) return;
  next();
}

function signedSong(song: Record<string, any>, userId: number) {
  const jobId = song.audioFile;
  return {
    ...song,
    audioUrl: song.status === 1 && jobId
      ? `/api/audio?file=${encodeURIComponent(jobId)}&token=${encodeURIComponent(signSongAudioToken(userId, jobId))}`
      : null,
    audioDownloadName: song.status === 1 && jobId
      ? `${String(song.title || 'naghm-song').replace(/[\\/:*?"<>|]+/g, '-').slice(0, 100)}${path.extname(jobId)}`
      : null,
  };
}

async function getUsage(userId: number, usageDay = riyadhDay()) {
  const [row] = await db.select().from(dailySongUsage)
    .where(and(eq(dailySongUsage.userId, userId), eq(dailySongUsage.usageDay, usageDay))).limit(1);
  const used = row?.songsUsed ?? 0;
  return { day: usageDay, used, limit: LIMIT_PER_DAY, remaining: Math.max(0, LIMIT_PER_DAY - used) };
}

const generationSchema = z.object({
  title: z.string().trim().min(2).max(140),
  prompt: z.string().trim().min(8).max(2500),
  lyrics: z.string().max(12000).default(''),
  dialect: z.string().max(80).default(''),
  maqam: z.string().max(80).default(''),
  rhythm: z.string().max(80).default(''),
  bpm: z.number().int().min(30).max(300).nullable().optional(),
  language: z.string().min(2).max(12).default('unknown'),
  voice: z.enum(['male', 'female', 'instrumental']).default('male'),
  engine: z.enum(['auto', 'acestep', 'heartmula']).default('auto'),
  adapterId: z.string().uuid().nullable().default(null),
  durationSec: z.number().int().min(10).max(600).default(240),
});

const editSchema = z.object({
  title: z.string().trim().min(2).max(140),
  prompt: z.string().trim().min(8).max(2500),
  lyrics: z.string().max(12000).default(''),
  dialect: z.string().max(80).default(''),
  maqam: z.string().max(80).default(''),
  rhythm: z.string().max(80).default(''),
  bpm: z.preprocess((value) => value === '' || value == null ? undefined : Number(value), z.number().int().min(30).max(300).optional()),
  language: z.string().min(2).max(12).default('unknown'),
  voice: z.enum(['male', 'female', 'instrumental']).default('male'),
  taskType: z.enum(['cover', 'repaint', 'complete']).default('cover'),
  repaintingStart: z.coerce.number().min(0).default(0),
  repaintingEnd: z.preprocess((value) => value === '' || value == null ? undefined : Number(value), z.number().min(0).optional()),
  audioCoverStrength: z.coerce.number().min(0).max(1).default(0.8),
});

async function makeDailySong(userId: number, usageDay: string, payload: z.infer<typeof generationSchema>) {
  return db.transaction(async (tx) => {
    const quotaRows = await tx.insert(dailySongUsage)
      .values({ userId, usageDay, songsUsed: 1 })
      .onConflictDoUpdate({
        target: [dailySongUsage.userId, dailySongUsage.usageDay],
        set: { songsUsed: sql`${dailySongUsage.songsUsed} + 1`, updatedAt: new Date() },
        setWhere: sql`${dailySongUsage.songsUsed} < ${LIMIT_PER_DAY}`,
      })
      .returning();
    if (!quotaRows.length) return null;
    const [song] = await tx.insert(songs).values({
      userId,
      title: payload.title,
      prompt: payload.prompt,
      lyrics: payload.lyrics,
      diacritizedLyrics: payload.lyrics,
      diacriticsRatio: 0,
      dialect: payload.dialect || 'Auto',
      maqam: payload.maqam || 'Auto',
      rhythm: payload.rhythm || 'Auto',
      bpm: payload.bpm ?? 100,
      model: payload.engine,
      thinking: true,
      status: 0,
      refunded: false,
      quotaDay: usageDay,
    }).returning();
    return { song, used: quotaRows[0].songsUsed };
  });
}

async function refundDailyUsage(songId: number, userId: number, message: string) {
  return db.transaction(async (tx) => {
    const [failed] = await tx.update(songs).set({
      status: 2, refunded: true, errorMessage: message.slice(0, 600), updatedAt: new Date(),
    }).where(and(eq(songs.id, songId), eq(songs.userId, userId), eq(songs.refunded, false))).returning();
    if (failed?.quotaDay) {
      await tx.update(dailySongUsage).set({
        songsUsed: sql`GREATEST(${dailySongUsage.songsUsed} - 1, 0)`, updatedAt: new Date(),
      }).where(and(eq(dailySongUsage.userId, userId), eq(dailySongUsage.usageDay, failed.quotaDay)));
    }
    const [song] = await tx.select().from(songs).where(and(eq(songs.id, songId), eq(songs.userId, userId))).limit(1);
    return song;
  });
}

const app = express();
app.disable('x-powered-by');
if (process.env['TRUST_PROXY']) app.set('trust proxy', Number(process.env['TRUST_PROXY']));
app.use(security);
app.use(express.json({ limit: '2mb' }));

app.get('/api/health', (_req, res) => res.json({ status: 'ok', app: 'naghm-studio', date: new Date().toISOString() }));

app.get('/api/engines/public', async (_req, res) => {
  try {
    const response = await workerRequest('/api/v1/engines');
    const body = await response.json().catch(() => ({})) as any;
    if (!response.ok) return void res.status(503).json({ ready: false, engines: {} });
    const engines = body?.engines || {};
    res.json({
      ready: true,
      engines: {
        acestep: { ready: Boolean(engines.acestep?.ready) },
        acestep_complete_supported: Boolean(engines.acestep?.complete_supported),
        heartmula: { ready: Boolean(engines.heartmula?.ready) },
        separator: {
          ready: Boolean(engines.separator?.ready),
          profiles: {
            two_stem: Boolean(engines.separator?.profiles?.two_stem?.ready),
          },
        },
      },
    });
  } catch {
    res.status(503).json({ ready: false, engines: {} });
  }
});

app.get('/api/training/access', requireAuth, (req: AuthRequest, res) => {
  res.json({ allowed: trainingAdminAllowed(req), configured: Boolean((process.env['NAGHM_TRAINING_ADMIN_EMAILS'] || '').trim()) });
});

app.get('/api/training/system', requireAuth, async (req: AuthRequest, res) => {
  if (!requireTrainingAdmin(req, res)) return;
  try {
    const response = await workerRequest('/api/v1/training/system');
    res.status(response.status).json(await response.json().catch(() => ({})));
  } catch (error) {
    res.status(503).json({ error: error instanceof Error ? error.message : 'Training system status unavailable.' });
  }
});

app.get('/api/training/datasets', requireAuth, async (req: AuthRequest, res) => {
  if (!requireTrainingAdmin(req, res)) return;
  try {
    const response = await workerRequest('/api/v1/training/datasets');
    res.status(response.status).json(await response.json().catch(() => ({})));
  } catch (error) {
    res.status(503).json({ error: error instanceof Error ? error.message : 'Training datasets unavailable.' });
  }
});

app.post('/api/training/datasets', requireAuth, requireTrainingAdminMiddleware, trainingUpload.single('archive'), cleanupTemporaryUpload, async (req: AuthRequest, res) => {
  const archive = req.file;
  if (!archive) return void res.status(400).json({ error: 'Upload a ZIP containing manifest.csv and the associated audio tracks.' });
  if (!archive.originalname.toLowerCase().endsWith('.zip')) return void res.status(415).json({ error: 'Only ZIP training datasets are supported.' });
  try {
    const form = new FormData();
    form.append('archive', await openAsBlob(archive.path, { type: 'application/zip' }), archive.originalname);
    form.append('name', String(req.body?.name || 'Naghm training dataset').slice(0, 80));
    const response = await workerRequest('/api/v1/training/datasets/import', { method: 'POST', body: form }, 35 * 60 * 1000);
    const body = await response.json().catch(() => ({}));
    res.status(response.status).json(body);
  } catch (error) {
    res.status(502).json({ error: error instanceof Error ? error.message : 'Training dataset import failed.' });
  }
});

app.post('/api/training/preprocess', requireAuth, async (req: AuthRequest, res) => {
  if (!requireTrainingAdmin(req, res)) return;
  try {
    const response = await workerRequest('/api/v1/training/preprocess', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(req.body || {}),
    }, 60_000);
    res.status(response.status).json(await response.json().catch(() => ({})));
  } catch (error) {
    res.status(502).json({ error: error instanceof Error ? error.message : 'ACE-Step preprocessing could not be queued.' });
  }
});

app.post('/api/training/start', requireAuth, async (req: AuthRequest, res) => {
  if (!requireTrainingAdmin(req, res)) return;
  try {
    const response = await workerRequest('/api/v1/training/start', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(req.body || {}),
    }, 60_000);
    res.status(response.status).json(await response.json().catch(() => ({})));
  } catch (error) {
    res.status(502).json({ error: error instanceof Error ? error.message : 'ACE-Step training could not be queued.' });
  }
});

app.get('/api/training/runs', requireAuth, async (req: AuthRequest, res) => {
  if (!requireTrainingAdmin(req, res)) return;
  try {
    const response = await workerRequest('/api/v1/training/runs');
    res.status(response.status).json(await response.json().catch(() => ({})));
  } catch (error) {
    res.status(503).json({ error: error instanceof Error ? error.message : 'Training runs unavailable.' });
  }
});

app.get('/api/training/runs/:id', requireAuth, async (req: AuthRequest, res) => {
  if (!requireTrainingAdmin(req, res)) return;
  const id = req.params['id'] || '';
  if (!/^[a-f0-9-]{36}$/.test(id)) return void res.status(400).json({ error: 'Invalid training run ID.' });
  try {
    const response = await workerRequest(`/api/v1/training/runs/${id}`);
    res.status(response.status).json(await response.json().catch(() => ({})));
  } catch (error) {
    res.status(503).json({ error: error instanceof Error ? error.message : 'Training status unavailable.' });
  }
});

app.post('/api/training/runs/:id/stop', requireAuth, async (req: AuthRequest, res) => {
  if (!requireTrainingAdmin(req, res)) return;
  const id = req.params['id'] || '';
  if (!/^[a-f0-9-]{36}$/.test(id)) return void res.status(400).json({ error: 'Invalid training run ID.' });
  try {
    const response = await workerRequest(`/api/v1/training/runs/${id}/stop`, { method: 'POST' }, 30_000);
    res.status(response.status).json(await response.json().catch(() => ({})));
  } catch (error) {
    res.status(502).json({ error: error instanceof Error ? error.message : 'Training stop request failed.' });
  }
});

app.get('/api/engines/readiness', requireAuth, requireTrainingAdminMiddleware, async (_req, res) => {
  try {
    const response = await workerRequest('/api/v1/engines');
    const body = await response.json().catch(() => ({}));
    res.status(response.status).json(body);
  } catch (error) {
    res.status(503).json({ ready: false, error: error instanceof Error ? error.message : 'Local music worker is unavailable.' });
  }
});

app.get('/api/storage/diagnostics', requireAuth, requireTrainingAdminMiddleware, async (_req, res) => {
  try {
    const enginesResponse = await workerRequest('/api/v1/engines');
    const engines = await enginesResponse.json().catch(() => ({})) as any;
    const disk = fs.statfsSync(STORAGE);
    const diskTotal = disk.blocks * disk.bsize;
    const diskFree = disk.bavail * disk.bsize;
    res.json({
      hardware: {
        cpuCores: os.cpus().length, totalMemBytes: os.totalmem(), freeMemBytes: os.freemem(),
        platform: `${os.platform()} ${os.arch()}`,
        hasNvidiaGpu: Boolean(engines?.hardware?.cuda_available),
        gpuNames: engines?.hardware?.cuda_device_names || [],
      },
      storage: { diskTotalBytes: diskTotal, diskFreeBytes: diskFree, diskUsedBytes: diskTotal - diskFree, maxUploadBytes: 200 * 1024 * 1024 },
      engines: engines?.engines || {}, checkedAt: new Date().toISOString(),
    });
  } catch (error) {
    res.status(503).json({ error: error instanceof Error ? error.message : 'Diagnostics unavailable.' });
  }
});

app.get('/api/me/dashboard', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const [userSongs, userAudio] = await Promise.all([
      db.select().from(songs).where(eq(songs.userId, user.id)).orderBy(desc(songs.createdAt)).limit(100),
      db.select().from(audioFiles).where(eq(audioFiles.userId, user.id)).orderBy(desc(audioFiles.createdAt)).limit(100),
    ]);
    const quota = await getUsage(user.id);
    res.json({
      user: { ...user, credits: quota.remaining },
      songs: userSongs.map((song) => signedSong(song, user.id)),
      audioFiles: userAudio,
      transactions: [],
      loraClips: [],
      dailyQuota: quota,
      gpuServer: null,
    });
  } catch (error) {
    res.status(500).json({ error: error instanceof Error ? error.message : 'Dashboard could not be loaded.' });
  }
});

app.get('/api/adapters', requireAuth, async (_req: AuthRequest, res) => {
  try {
    const response = await workerRequest('/api/v1/adapters');
    const body = await response.json().catch(() => ({}));
    res.status(response.status).json(body);
  } catch (error) {
    res.status(503).json({ error: error instanceof Error ? error.message : 'Trained adapters are unavailable.' });
  }
});

app.post('/api/songs/generate', requireAuth, async (req: AuthRequest, res) => {
  const parsed = generationSchema.safeParse(req.body);
  if (!parsed.success) return void res.status(400).json({ error: parsed.error.issues[0]?.message || 'Invalid generation request.' });
  const input = parsed.data;
  if (input.adapterId && input.engine === 'heartmula') {
    return void res.status(422).json({ error: 'Trained ACE-Step adapters can only be used with the ACE-Step 1.5 engine.' });
  }
  if (input.voice !== 'instrumental' && input.lyrics.trim().length < 4) {
    return void res.status(422).json({ error: 'Add lyrics for a vocal song, or choose instrumental mode.' });
  }
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const engineResponse = await workerRequest('/api/v1/engines');
    if (!engineResponse.ok) return void res.status(503).json({ error: 'Local engine worker is unavailable. No quota was used.' });
    const engineReport = await engineResponse.json() as any;
    const engines = engineReport.engines || {};
    const aceReady = Boolean(engines.acestep?.ready);
    const heartReady = Boolean(engines.heartmula?.ready);
    const requestedReady = input.adapterId ? aceReady
      : input.engine === 'acestep' ? aceReady
      : input.engine === 'heartmula' ? heartReady && input.durationSec <= 240
      : input.durationSec > 240 ? aceReady
      : (aceReady || heartReady);
    if (!requestedReady) {
      return void res.status(503).json({
        error: 'No installed local generation checkpoint is ready for this request. Install licensed model weights and verify the worker health first. No quota was used.',
        engines,
      });
    }
    const usageDay = riyadhDay();
    const created = await makeDailySong(user.id, usageDay, input);
    if (!created) {
      const quota = await getUsage(user.id, usageDay);
      return void res.status(429).json({ error: 'Daily song limit reached. Your allowance resets at 00:00 Asia/Riyadh.', dailyQuota: quota });
    }
    let acceptedWorkerJobId: string | null = null;
    try {
      const workerPayload = {
        title: input.title, prompt: input.prompt, lyrics: input.lyrics,
        dialect: input.dialect, maqam: input.maqam, rhythm: input.rhythm,
        bpm: input.bpm ?? null, language: input.language, voice: input.voice,
        engine: input.adapterId ? 'acestep' : input.engine,
        adapter_id: input.adapterId,
        adapter_scale: 1.0,
        duration_sec: input.durationSec,
      };
      const workerResponse = await workerRequest('/api/v1/generate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(workerPayload),
      }, 30_000);
      const workerData = await workerResponse.json().catch(() => ({})) as any;
      if (!workerResponse.ok || !workerData.job_id) throw new Error(workerData.detail || workerData.error || `Worker rejected generation (${workerResponse.status}).`);
      acceptedWorkerJobId = String(workerData.job_id);
      const [song] = await db.update(songs).set({ taskId: acceptedWorkerJobId, updatedAt: new Date() }).where(eq(songs.id, created.song.id)).returning();
      if (!song) throw new Error('The generation job was accepted but could not be linked to the account record.');
      const quota = await getUsage(user.id, usageDay);
      return void res.status(202).json({ song, taskId: acceptedWorkerJobId, status: 0, dailyQuota: quota });
    } catch (error) {
      if (acceptedWorkerJobId) {
        try { await workerRequest(`/api/v1/jobs/${encodeURIComponent(acceptedWorkerJobId)}`, { method: 'DELETE' }, 10_000); }
        catch { /* Best-effort cleanup only; a running job may reject deletion. */ }
      }
      const failed = await refundDailyUsage(created.song.id, user.id, error instanceof Error ? error.message : 'Worker request failed.');
      const quota = await getUsage(user.id, usageDay);
      return void res.status(502).json({ error: error instanceof Error ? error.message : 'Local worker failed.', song: failed, dailyQuota: quota });
    }
  } catch (error) {
    return void res.status(500).json({ error: error instanceof Error ? error.message : 'Generation request failed.' });
  }
});

app.post('/api/songs/edit', requireAuth, upload.single('file'), cleanupTemporaryUpload, async (req: AuthRequest, res) => {
  const uploadedFile = req.file;
  if (!uploadedFile) return void res.status(400).json({ error: 'Choose a source audio file.' });
  const ext = path.extname(uploadedFile.originalname).toLowerCase();
  if (!['.wav', '.mp3', '.flac', '.ogg', '.m4a', '.aac', '.opus'].includes(ext)) {
    return void res.status(415).json({ error: 'Unsupported source audio format.' });
  }
  const parsed = editSchema.safeParse({
    title: String(req.body?.title || ''),
    prompt: String(req.body?.prompt || ''),
    lyrics: String(req.body?.lyrics || ''),
    dialect: String(req.body?.dialect || ''),
    maqam: String(req.body?.maqam || ''),
    rhythm: String(req.body?.rhythm || ''),
    bpm: req.body?.bpm,
    language: String(req.body?.language || 'unknown'),
    voice: String(req.body?.voice || 'male'),
    taskType: String(req.body?.taskType || 'cover'),
    repaintingStart: req.body?.repaintingStart ?? 0,
    repaintingEnd: req.body?.repaintingEnd,
    audioCoverStrength: req.body?.audioCoverStrength ?? 0.8,
  });
  if (!parsed.success) return void res.status(400).json({ error: parsed.error.issues[0]?.message || 'Invalid edit request.' });
  const input = parsed.data;
  if (input.taskType === 'repaint' && input.repaintingEnd !== undefined && input.repaintingEnd <= input.repaintingStart) {
    return void res.status(422).json({ error: 'Repaint end time must be greater than its start time.' });
  }
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const engineResponse = await workerRequest('/api/v1/engines');
    if (!engineResponse.ok) return void res.status(503).json({ error: 'Local engine worker is unavailable. No quota was used.' });
    const engineReport = await engineResponse.json() as any;
    if (!engineReport?.engines?.acestep?.ready) {
      return void res.status(503).json({ error: 'ACE-Step 1.5 must have a verified local checkpoint before source-audio editing. No quota was used.' });
    }
    const usageDay = riyadhDay();
    const created = await makeDailySong(user.id, usageDay, {
      title: input.title, prompt: input.prompt, lyrics: input.lyrics, dialect: input.dialect,
      maqam: input.maqam, rhythm: input.rhythm, bpm: input.bpm ?? null, language: input.language,
      voice: input.voice, engine: 'acestep', durationSec: 240,
    });
    if (!created) {
      const quota = await getUsage(user.id, usageDay);
      return void res.status(429).json({ error: 'Daily song limit reached. Your allowance resets at 00:00 Asia/Riyadh.', dailyQuota: quota });
    }
    let acceptedWorkerJobId: string | null = null;
    try {
      const form = new FormData();
      form.append('file', await openAsBlob(uploadedFile.path, { type: uploadedFile.mimetype || 'application/octet-stream' }), uploadedFile.originalname);
      form.append('title', input.title);
      form.append('prompt', input.prompt);
      form.append('lyrics', input.lyrics);
      form.append('dialect', input.dialect);
      form.append('maqam', input.maqam);
      form.append('rhythm', input.rhythm);
      if (input.bpm !== undefined) form.append('bpm', String(input.bpm));
      form.append('language', input.language);
      form.append('voice', input.voice);
      form.append('task_type', input.taskType);
      form.append('repainting_start', String(input.repaintingStart));
      if (input.repaintingEnd !== undefined) form.append('repainting_end', String(input.repaintingEnd));
      form.append('audio_cover_strength', String(input.audioCoverStrength));
      const workerResponse = await workerRequest('/api/v1/edit', { method: 'POST', body: form }, 60_000);
      const workerData = await workerResponse.json().catch(() => ({})) as any;
      if (!workerResponse.ok || !workerData.job_id) {
        throw new Error(workerData.detail || workerData.error || `Worker rejected audio edit (${workerResponse.status}).`);
      }
      acceptedWorkerJobId = String(workerData.job_id);
      const actualDuration = Number(workerData.duration_sec);
      if (!Number.isFinite(actualDuration) || actualDuration < 10 || actualDuration > 600) {
        throw new Error('Local worker returned an invalid source duration for the edit job.');
      }
      const [song] = await db.update(songs).set({ taskId: acceptedWorkerJobId, durationSec: Math.round(actualDuration), updatedAt: new Date() })
        .where(eq(songs.id, created.song.id)).returning();
      if (!song) throw new Error('The audio-edit job was accepted but could not be linked to the account record.');
      return void res.status(202).json({ song, taskId: acceptedWorkerJobId, status: 0, dailyQuota: await getUsage(user.id, usageDay) });
    } catch (error) {
      if (acceptedWorkerJobId) {
        try { await workerRequest(`/api/v1/jobs/${encodeURIComponent(acceptedWorkerJobId)}`, { method: 'DELETE' }, 10_000); }
        catch { /* Best-effort cleanup only; a running job may reject deletion. */ }
      }
      const failed = await refundDailyUsage(created.song.id, user.id, error instanceof Error ? error.message : 'Audio edit failed.');
      return void res.status(502).json({ error: error instanceof Error ? error.message : 'Local audio edit failed.', song: failed, dailyQuota: await getUsage(user.id, usageDay) });
    }
  } catch (error) {
    return void res.status(500).json({ error: error instanceof Error ? error.message : 'Audio edit request failed.' });
  }
});

app.post('/api/songs/:id/poll', requireAuth, async (req: AuthRequest, res) => {
  const songId = Number(req.params['id']);
  if (!Number.isSafeInteger(songId) || songId < 1) return void res.status(400).json({ error: 'Invalid song identifier.' });
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const [song] = await db.select().from(songs).where(and(eq(songs.id, songId), eq(songs.userId, user.id))).limit(1);
    if (!song) return void res.status(404).json({ error: 'Song not found.' });
    if (!song.taskId || song.status !== 0) return void res.json({ song: signedSong(song, user.id), status: song.status, dailyQuota: await getUsage(user.id) });
    const workerResponse = await workerRequest(`/api/v1/jobs/${encodeURIComponent(song.taskId)}`);
    const job = await workerResponse.json().catch(() => ({})) as any;
    if (workerResponse.status === 404) {
      const lost = await refundDailyUsage(song.id, user.id, 'The generation job was lost. Your daily allowance was refunded.');
      return void res.json({ song: lost, status: 2, dailyQuota: await getUsage(user.id) });
    }
    if (!workerResponse.ok) return void res.status(502).json({ error: 'Local task status unavailable.' });
    if (job.status === 'succeeded') {
      const result = job.result || {};
      const adapterApplied = result.adapter_loaded === true && typeof result.adapter_id === 'string';
      const adapterAudit = adapterApplied ? JSON.stringify({
        adapter_id: result.adapter_id,
        adapter_name: typeof result.adapter_name === 'string' ? result.adapter_name : null,
        adapter_weights_sha256: typeof result.adapter_weights_sha256 === 'string' ? result.adapter_weights_sha256 : null,
      }) : song.notes;
      const [updated] = await db.update(songs).set({
        status: 1, audioFile: song.taskId, durationSec: result.duration_sec ?? null,
        audioSizeBytes: result.audio_bytes ?? null,
        model: adapterApplied
          ? `ACE-Step 1.5 · ${String(result.adapter_name || result.adapter_id)}`
          : String(result.engine || song.model),
        notes: adapterAudit,
        errorMessage: null, updatedAt: new Date(),
      }).where(eq(songs.id, song.id)).returning();
      return void res.json({ song: signedSong(updated, user.id), status: 1, dailyQuota: await getUsage(user.id) });
    }
    if (job.status === 'failed') {
      const failed = await refundDailyUsage(song.id, user.id, 'Local model generation failed.');
      return void res.json({ song: failed, status: 2, dailyQuota: await getUsage(user.id) });
    }
    return void res.json({ song, status: 0, workerStatus: job.status, dailyQuota: await getUsage(user.id) });
  } catch (error) {
    res.status(502).json({ error: error instanceof Error ? error.message : 'Task polling failed.' });
  }
});

app.delete('/api/songs/:id', requireAuth, async (req: AuthRequest, res) => {
  const songId = Number(req.params['id']);
  if (!Number.isSafeInteger(songId) || songId < 1) return void res.status(400).json({ error: 'Invalid song identifier.' });
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const [existing] = await db.select().from(songs).where(and(eq(songs.id, songId), eq(songs.userId, user.id))).limit(1);
    if (!existing) return void res.status(404).json({ error: 'Song not found.' });
    if (existing.status === 0) return void res.status(409).json({ error: 'A song job is still running. Wait for it to finish or fail before deleting it.' });
    if (existing.taskId) {
      try { await workerRequest(`/api/v1/jobs/${encodeURIComponent(existing.taskId)}`, { method: 'DELETE' }, 10_000); }
      catch { /* A storage cleanup failure must not expose or block the user's database deletion. */ }
    }
    const deleted = await db.delete(songs).where(and(eq(songs.id, songId), eq(songs.userId, user.id))).returning({ id: songs.id });
    res.json({ deleted: deleted.length > 0 });
  } catch (error) {
    res.status(500).json({ error: error instanceof Error ? error.message : 'Delete failed.' });
  }
});

app.get('/api/audio', async (req, res) => {
  const fileId = String(req.query['file'] || '');
  const token = String(req.query['token'] || '');
  if (!/^[a-f0-9-]{36}$/.test(fileId)) return void res.status(400).json({ error: 'Invalid audio identifier.' });
  const userId = verifySongAudioToken(fileId, token);
  if (!userId) return void res.status(403).json({ error: 'Invalid or expired audio access token.' });
  try {
    const [ownedSong] = await db.select({ id: songs.id })
      .from(songs)
      .where(and(
        eq(songs.audioFile, fileId),
        eq(songs.userId, userId),
        eq(songs.status, 1),
      ))
      .limit(1);
    if (!ownedSong) return void res.status(404).json({ error: 'Completed audio was not found for this account.' });
    const workerResponse = await workerRequest(`/api/v1/audio/${fileId}`, {
      headers: req.headers.range ? { Range: req.headers.range } : {},
    }, 60_000);
    if (!workerResponse.ok && workerResponse.status !== 206) return void res.status(workerResponse.status).json({ error: 'Audio is not available.' });
    if (!workerResponse.body) return void res.status(502).json({ error: 'Audio worker returned an empty response stream.' });
    const mediaType = workerResponse.headers.get('content-type') || 'application/octet-stream';
    res.setHeader('Content-Type', mediaType);
    res.setHeader('X-Content-Type-Options', 'nosniff');
    const contentLength = workerResponse.headers.get('content-length');
    if (contentLength) res.setHeader('Content-Length', contentLength);
    const range = workerResponse.headers.get('content-range');
    if (range) res.setHeader('Content-Range', range);
    const acceptRanges = workerResponse.headers.get('accept-ranges');
    if (acceptRanges) res.setHeader('Accept-Ranges', acceptRanges);
    res.status(workerResponse.status);
    const audioStream = Readable.fromWeb(workerResponse.body as import('node:stream/web').ReadableStream);
    audioStream.once('error', (streamError) => res.destroy(streamError));
    res.once('close', () => { if (!res.writableFinished && !audioStream.destroyed) audioStream.destroy(new Error('Client disconnected during audio streaming.')); });
    audioStream.pipe(res);
  } catch (error) {
    res.status(502).json({ error: error instanceof Error ? error.message : 'Audio proxy failed.' });
  }
});

app.post('/api/stems/separate', requireAuth, upload.single('file'), cleanupTemporaryUpload, async (req: AuthRequest, res) => {
  const uploadedFile = req.file;
  if (!uploadedFile) return void res.status(400).json({ error: 'Choose an audio file first.' });
  const profile = String(req.body?.profile || 'two_stem');
  if (profile !== 'two_stem') return void res.status(400).json({ error: 'Only the Naghm core BS-RoFormer two-stem profile is included in this release.' });
  try {
    const form = new FormData();
    form.append('file', await openAsBlob(uploadedFile.path, { type: uploadedFile.mimetype || 'application/octet-stream' }), uploadedFile.originalname);
    form.append('profile', profile);
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const response = await workerRequest('/api/v1/stems/separate', { method: 'POST', body: form }, 60_000);
    const data = await response.json().catch(() => ({})) as any;
    if (!response.ok || !data.job_id) return void res.status(response.status).json(data);
    try {
      await db.insert(stemJobs).values({ userId: user.id, workerJobId: data.job_id });
    } catch (insertError) {
      // Do not leave an unowned worker job when the ownership row cannot be committed.
      try { await workerRequest(`/api/v1/jobs/${encodeURIComponent(data.job_id)}`, { method: 'DELETE' }, 10_000); }
      catch { /* Preserve the database error; orphan cleanup can be handled by the worker's retention sweep. */ }
      throw insertError;
    }
    res.status(response.status).json(data);
  } catch (error) {
    res.status(502).json({ error: error instanceof Error ? error.message : 'Stem service unavailable.' });
  }
});

app.delete('/api/stems/:jobId', requireAuth, async (req: AuthRequest, res) => {
  const jobId = req.params['jobId'] || '';
  if (!/^[a-f0-9-]{36}$/.test(jobId)) return void res.status(400).json({ error: 'Invalid separation job ID.' });
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const [ownedJob] = await db.select().from(stemJobs).where(and(eq(stemJobs.workerJobId, jobId), eq(stemJobs.userId, user.id))).limit(1);
    if (!ownedJob) return void res.status(404).json({ error: 'Separation job not found.' });
    const response = await workerRequest(`/api/v1/jobs/${jobId}`, { method: 'DELETE' }, 15_000);
    const body = await response.json().catch(() => ({})) as any;
    if (!response.ok) return void res.status(response.status).json({ error: body.detail || 'Worker could not delete this job.' });
    await db.delete(stemJobs).where(and(eq(stemJobs.workerJobId, jobId), eq(stemJobs.userId, user.id)));
    res.json({ deleted: true });
  } catch (error) {
    res.status(502).json({ error: error instanceof Error ? error.message : 'Stem job deletion failed.' });
  }
});

app.get('/api/stems/:jobId', requireAuth, async (req: AuthRequest, res) => {
  const jobId = req.params['jobId'] || '';
  if (!/^[a-f0-9-]{36}$/.test(jobId)) return void res.status(400).json({ error: 'Invalid separation job ID.' });
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const [ownedJob] = await db.select().from(stemJobs).where(and(eq(stemJobs.workerJobId, jobId), eq(stemJobs.userId, user.id))).limit(1);
    if (!ownedJob) return void res.status(404).json({ error: 'Separation job not found.' });
    const response = await workerRequest(`/api/v1/jobs/${jobId}`);
    res.status(response.status).json(await response.json());
  } catch (error) {
    res.status(502).json({ error: error instanceof Error ? error.message : 'Stem status unavailable.' });
  }
});

app.get('/api/stems/:jobId/:filename', requireAuth, async (req: AuthRequest, res) => {
  const jobId = req.params['jobId'] || '';
  const filename = req.params['filename'] || '';
  if (!/^[a-f0-9-]{36}$/.test(jobId) || !/^[A-Za-z0-9_. -]{1,180}\.wav$/.test(filename)) return void res.status(400).json({ error: 'Invalid stem path.' });
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const [ownedJob] = await db.select().from(stemJobs).where(and(eq(stemJobs.workerJobId, jobId), eq(stemJobs.userId, user.id))).limit(1);
    if (!ownedJob) return void res.status(404).json({ error: 'Separation job not found.' });
    const response = await workerRequest(`/api/v1/stems/${jobId}/${encodeURIComponent(filename)}`, {}, 60_000);
    if (!response.ok) return void res.status(response.status).json({ error: 'Stem file unavailable.' });
    if (!response.body) return void res.status(502).json({ error: 'Stem worker returned an empty response stream.' });
    res.setHeader('Content-Type', 'audio/wav');
    res.setHeader('Content-Disposition', `attachment; filename="${filename.replace(/"/g, '')}"`);
    const stemStream = Readable.fromWeb(response.body as import('node:stream/web').ReadableStream);
    stemStream.once('error', (streamError) => res.destroy(streamError));
    res.once('close', () => { if (!res.writableFinished && !stemStream.destroyed) stemStream.destroy(new Error('Client disconnected during stem streaming.')); });
    stemStream.pipe(res);
  } catch (error) {
    res.status(502).json({ error: error instanceof Error ? error.message : 'Stem download failed.' });
  }
});

app.get('/api/audio-files', requireAuth, async (req: AuthRequest, res) => {
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const files = await db.select().from(audioFiles).where(eq(audioFiles.userId, user.id)).orderBy(desc(audioFiles.createdAt));
    res.json({ audioFiles: files });
  } catch (error) { res.status(500).json({ error: error instanceof Error ? error.message : 'Could not list files.' }); }
});

app.post('/api/audio-files', requireAuth, upload.single('file'), cleanupTemporaryUpload, async (req: AuthRequest, res) => {
  const uploadedFile = req.file;
  if (!uploadedFile) return void res.status(400).json({ error: 'Choose an audio file.' });
  const ext = path.extname(uploadedFile.originalname).toLowerCase();
  if (!['.wav', '.mp3', '.flac', '.ogg', '.m4a', '.aac', '.opus'].includes(ext)) return void res.status(415).json({ error: 'Unsupported audio format.' });
  let storedPath = '';
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const owned = await db.select({ id: audioFiles.id }).from(audioFiles).where(eq(audioFiles.userId, user.id));
    if (owned.length >= 100) return void res.status(409).json({ error: 'File limit reached (100). Delete a file first.' });
    const safeName = `${crypto.randomUUID()}${ext}`;
    storedPath = path.join(AUDIO_DIR, safeName);
    fs.renameSync(uploadedFile.path, storedPath);
    fs.chmodSync(storedPath, 0o600);
    const probeText = execFileSync('ffprobe', [
      '-protocol_whitelist', 'file', '-v', 'error', '-select_streams', 'a:0',
      '-show_entries', 'stream=sample_rate,channels:format=duration',
      '-of', 'json', storedPath,
    ], { encoding: 'utf8', timeout: 30_000, maxBuffer: 2 * 1024 * 1024 });
    const probe = JSON.parse(probeText) as { streams?: Array<{ sample_rate?: string; channels?: number }>; format?: { duration?: string } };
    const stream = probe.streams?.[0];
    const durationSec = Number(probe.format?.duration || 0);
    const sampleRate = Number(stream?.sample_rate || 0);
    const channels = Number(stream?.channels || 0);
    if (!stream || !Number.isFinite(durationSec) || durationSec <= 0 || sampleRate < 8000 || channels < 1) {
      throw new Error('The uploaded file is not a valid audio stream.');
    }
    const [record] = await db.insert(audioFiles).values({
      userId: user.id, title: path.basename(uploadedFile.originalname, ext).slice(0, 140),
      originalFilename: uploadedFile.originalname.slice(0, 255), storedFilename: safeName,
      mimeType: uploadedFile.mimetype || 'application/octet-stream', sizeBytes: uploadedFile.size,
      durationSec, sampleRate, channels, source: 'upload',
    }).returning();
    res.status(201).json({ audioFile: record });
  } catch (error) {
    if (storedPath) fs.rmSync(storedPath, { force: true });
    console.error('Audio upload rejected:', error);
    res.status(400).json({ error: 'The uploaded file is not a valid audio file or could not be saved.' });
  }
});

app.get('/api/audio-files/:id/download', requireAuth, async (req: AuthRequest, res) => {
  const id = Number(req.params['id']);
  if (!Number.isSafeInteger(id) || id < 1) return void res.status(400).json({ error: 'Invalid file identifier.' });
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const [row] = await db.select().from(audioFiles).where(and(eq(audioFiles.id, id), eq(audioFiles.userId, user.id))).limit(1);
    if (!row) return void res.status(404).json({ error: 'File not found.' });
    const filePath = path.join(AUDIO_DIR, path.basename(row.storedFilename));
    if (!fs.existsSync(filePath)) return void res.status(404).json({ error: 'Stored file is missing.' });
    res.download(filePath, row.originalFilename);
  } catch (error) { res.status(500).json({ error: error instanceof Error ? error.message : 'Download failed.' }); }
});

app.delete('/api/audio-files/:id', requireAuth, async (req: AuthRequest, res) => {
  const id = Number(req.params['id']);
  if (!Number.isSafeInteger(id) || id < 1) return void res.status(400).json({ error: 'Invalid file identifier.' });
  try {
    const user = await getOrCreateUser(req.user!.uid, req.user!.email ?? '', req.user!.name);
    const [row] = await db.select().from(audioFiles).where(and(eq(audioFiles.id, id), eq(audioFiles.userId, user.id))).limit(1);
    if (!row) return void res.status(404).json({ error: 'File not found.' });
    fs.rmSync(path.join(AUDIO_DIR, path.basename(row.storedFilename)), { force: true });
    await db.delete(audioFiles).where(eq(audioFiles.id, row.id));
    res.json({ deleted: true });
  } catch (error) { res.status(500).json({ error: error instanceof Error ? error.message : 'Delete failed.' }); }
});

app.use('/api', (_req, res) => { res.status(404).json({ error: 'Not found.' }); });

if (!isProduction) {
  const { createServer: createViteServer } = await import('vite');
  const vite = await createViteServer({ server: { middlewareMode: true, hmr: false, ws: false }, appType: 'spa' });
  app.use(vite.middlewares);
} else {
  const dist = path.resolve(__dirname, 'dist');
  app.use(express.static(dist));
  app.get('*', (_req, res) => res.sendFile(path.join(dist, 'index.html')));
}

// Keep API failures machine-readable (including Multer and JSON body-parser errors).
app.use((error: unknown, _req: Request, res: Response, next: NextFunction) => {
  if (res.headersSent) return next(error);
  const candidate = error as { name?: string; code?: string; type?: string; status?: number; message?: string };
  if (candidate?.name === 'MulterError') {
    const status = candidate.code === 'LIMIT_FILE_SIZE' ? 413 : 400;
    return void res.status(status).json({ error: status === 413 ? 'Uploaded file exceeds the configured size limit.' : 'The uploaded file could not be accepted.' });
  }
  if (candidate?.type === 'entity.parse.failed' || (candidate?.name === 'SyntaxError' && candidate?.message?.includes('JSON'))) {
    return void res.status(400).json({ error: 'Request body contains invalid JSON.' });
  }
  if (candidate?.type === 'entity.too.large' || candidate?.status === 413) {
    return void res.status(413).json({ error: 'Request body exceeds the configured size limit.' });
  }
  console.error('Unhandled request middleware error:', error);
  return void res.status(500).json({ error: 'Internal server error.' });
});

app.listen(PORT, '0.0.0.0', () => console.log(`Naghm Studio listening on ${PORT}; local worker: ${WORKER_URL}`));
