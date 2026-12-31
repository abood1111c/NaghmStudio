import crypto from 'node:crypto';

const SECRET = process.env['STREAM_SIGNING_SECRET'] || (process.env['NODE_ENV'] === 'production' ? '' : crypto.randomBytes(32).toString('hex'));
if (SECRET.length < 32) throw new Error('STREAM_SIGNING_SECRET must be configured with at least 32 characters.');

/**
 * Signs a local music-worker audio access token bound to (userId, audioFile)
 * so <audio> tags and download links can securely stream from the user's
 * private GPU server without needing Authorization headers on GET requests.
 */
export function signSongAudioToken(
  userId: number,
  audioFile: string,
  ttlSec = 7200,
): string {
  const exp = Math.floor(Date.now() / 1000) + ttlSec;
  const payload = `naghm-song.${userId}.${audioFile}.${exp}`;
  const sig = crypto.createHmac('sha256', SECRET).update(payload).digest('base64url');
  return `${userId}.${exp}.${sig}`;
}

export function verifySongAudioToken(
  audioFile: string,
  token: string,
): number | null {
  const parts = token.split('.');
  if (parts.length !== 3) return null;
  const [userIdStr, expStr, sig] = parts;
  const userId = Number(userIdStr);
  const exp = Number(expStr);
  if (!Number.isInteger(userId) || userId <= 0) return null;
  if (!Number.isInteger(exp) || exp < Math.floor(Date.now() / 1000)) return null;

  const payload = `naghm-song.${userId}.${audioFile}.${exp}`;
  const expected = crypto.createHmac('sha256', SECRET).update(payload).digest('base64url');
  const sigBuf = Buffer.from(sig);
  const expBuf = Buffer.from(expected);
  if (sigBuf.length !== expBuf.length) return null;
  return crypto.timingSafeEqual(sigBuf, expBuf) ? userId : null;
}
