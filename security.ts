import type { Request, Response, NextFunction } from 'express';

const hits = new Map<string, { n: number; reset: number }>();
setInterval(() => { const now = Date.now(); for (const [k, v] of hits) if (v.reset < now) hits.delete(k); }, 60_000).unref();

export function security(req: Request, res: Response, next: NextFunction): void {
  res.set({ 'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'no-referrer',
    'Content-Security-Policy': "frame-ancestors 'none'; object-src 'none'; base-uri 'self'", 'Strict-Transport-Security': 'max-age=31536000' });
  if (!req.path.startsWith('/api/')) return next();
  // Writes get a tighter budget than reads and polling.
  const write = req.method !== 'GET' && !req.path.endsWith('/poll');
  const key = `${req.ip}:${write ? 'w' : 'r'}`;
  const now = Date.now();
  let entry = hits.get(key);
  if (!entry || entry.reset < now) hits.set(key, entry = { n: 0, reset: now + 60_000 });
  if (++entry.n > (write ? 20 : 300)) return void res.status(429).set('Retry-After', '60').json({ error: 'Too many requests. Try again in a minute.' });
  // Never leak internal error details to clients.
  const json = res.json.bind(res);
  res.json = (body: any) => {
    if ((res.statusCode === 500 || res.statusCode === 502) && body?.error) {
      console.error(req.method, req.path, body.error);
      body = { ...body, error: 'The server could not complete this request.' };
    }
    return json(body);
  };
  next();
}
