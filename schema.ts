import { boolean, integer, pgTable, real, serial, text, timestamp, uniqueIndex } from 'drizzle-orm/pg-core';

export const users = pgTable('users', {
  id: serial('id').primaryKey(),
  uid: text('uid').notNull().unique(),
  email: text('email').notNull(),
  displayName: text('display_name').notNull().default(''),
  createdAt: timestamp('created_at').notNull().defaultNow(),
});

export const songs = pgTable('songs', {
  id: serial('id').primaryKey(),
  userId: integer('user_id').references(() => users.id).notNull(),
  title: text('title').notNull(),
  prompt: text('prompt').notNull(),
  lyrics: text('lyrics').notNull().default(''),
  diacritizedLyrics: text('diacritized_lyrics').notNull().default(''),
  diacriticsRatio: real('diacritics_ratio').notNull().default(0),
  dialect: text('dialect').notNull().default('Auto'),
  maqam: text('maqam').notNull().default('Auto'),
  rhythm: text('rhythm').notNull().default('Auto'),
  bpm: integer('bpm').notNull().default(100),
  model: text('model').notNull().default('auto'),
  thinking: boolean('thinking').notNull().default(true),
  taskId: text('task_id'),
  status: integer('status').notNull().default(0),
  audioFile: text('audio_file'),
  durationSec: real('duration_sec'),
  audioSizeBytes: integer('audio_size_bytes'),
  notes: text('notes'),
  errorMessage: text('error_message'),
  refunded: boolean('refunded').notNull().default(false),
  quotaDay: text('quota_day').notNull().default(''),
  createdAt: timestamp('created_at').notNull().defaultNow(),
  updatedAt: timestamp('updated_at').notNull().defaultNow(),
});

export const dailySongUsage = pgTable('daily_song_usage', {
  id: serial('id').primaryKey(),
  userId: integer('user_id').references(() => users.id).notNull(),
  usageDay: text('usage_day').notNull(),
  songsUsed: integer('songs_used').notNull().default(0),
  updatedAt: timestamp('updated_at').notNull().defaultNow(),
}, (table) => ({ userDayUnique: uniqueIndex('daily_song_usage_user_day_uq').on(table.userId, table.usageDay) }));

export const stemJobs = pgTable('stem_jobs', {
  id: serial('id').primaryKey(),
  userId: integer('user_id').references(() => users.id).notNull(),
  workerJobId: text('worker_job_id').notNull().unique(),
  createdAt: timestamp('created_at').notNull().defaultNow(),
});

export const audioFiles = pgTable('audio_files', {
  id: serial('id').primaryKey(),
  userId: integer('user_id').references(() => users.id).notNull(),
  title: text('title').notNull(),
  originalFilename: text('original_filename').notNull(),
  storedFilename: text('stored_filename').notNull().unique(),
  mimeType: text('mime_type').notNull(),
  sizeBytes: integer('size_bytes').notNull(),
  durationSec: real('duration_sec').notNull().default(0),
  sampleRate: integer('sample_rate').notNull().default(48000),
  channels: integer('channels').notNull().default(2),
  source: text('source').notNull().default('upload'),
  createdAt: timestamp('created_at').notNull().defaultNow(),
});
