-- Naghm Studio production database (PostgreSQL 15+).
CREATE TABLE IF NOT EXISTS users (
  id SERIAL PRIMARY KEY,
  uid TEXT NOT NULL UNIQUE,
  email TEXT NOT NULL,
  display_name TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS songs (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  prompt TEXT NOT NULL,
  lyrics TEXT NOT NULL DEFAULT '',
  diacritized_lyrics TEXT NOT NULL DEFAULT '',
  diacritics_ratio REAL NOT NULL DEFAULT 0,
  dialect TEXT NOT NULL DEFAULT 'Auto',
  maqam TEXT NOT NULL DEFAULT 'Auto',
  rhythm TEXT NOT NULL DEFAULT 'Auto',
  bpm INTEGER NOT NULL DEFAULT 100,
  model TEXT NOT NULL DEFAULT 'auto',
  thinking BOOLEAN NOT NULL DEFAULT TRUE,
  task_id TEXT,
  status INTEGER NOT NULL DEFAULT 0 CHECK (status IN (0,1,2)),
  audio_file TEXT,
  duration_sec REAL,
  audio_size_bytes INTEGER,
  notes TEXT,
  error_message TEXT,
  refunded BOOLEAN NOT NULL DEFAULT FALSE,
  quota_day TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMP NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);
ALTER TABLE songs ADD COLUMN IF NOT EXISTS quota_day TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_songs_user_created ON songs(user_id, created_at DESC);
CREATE TABLE IF NOT EXISTS daily_song_usage (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  usage_day TEXT NOT NULL,
  songs_used INTEGER NOT NULL DEFAULT 0 CHECK (songs_used >= 0 AND songs_used <= 5),
  updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
  UNIQUE (user_id, usage_day)
);
CREATE TABLE IF NOT EXISTS stem_jobs (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  worker_job_id TEXT NOT NULL UNIQUE,
  created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_stem_jobs_user_created ON stem_jobs(user_id, created_at DESC);
CREATE TABLE IF NOT EXISTS audio_files (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  original_filename TEXT NOT NULL,
  stored_filename TEXT NOT NULL UNIQUE,
  mime_type TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  duration_sec REAL NOT NULL DEFAULT 0,
  sample_rate INTEGER NOT NULL DEFAULT 48000,
  channels INTEGER NOT NULL DEFAULT 2,
  source TEXT NOT NULL DEFAULT 'upload',
  created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_audio_files_user_created ON audio_files(user_id, created_at DESC);
