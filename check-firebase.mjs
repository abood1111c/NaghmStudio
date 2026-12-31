// Real end-to-end Firebase check against YOUR project. Usage: npm run check:firebase
import 'dotenv/config';
import { initializeApp, cert } from 'firebase-admin/app';
import { getAuth } from 'firebase-admin/auth';
const need = ['FIREBASE_PROJECT_ID', 'FIREBASE_CLIENT_EMAIL', 'FIREBASE_PRIVATE_KEY', 'VITE_FIREBASE_API_KEY'];
const missing = need.filter((k) => !process.env[k] || /your-|replace-me|adminsdk@example/.test(process.env[k]));
if (missing.length) { console.error('Set real values in .env for:', missing.join(', ')); process.exit(1); }
const auth = getAuth(initializeApp({ credential: cert({ projectId: process.env.FIREBASE_PROJECT_ID,
  clientEmail: process.env.FIREBASE_CLIENT_EMAIL, privateKey: process.env.FIREBASE_PRIVATE_KEY.replace(/\\n/g, '\n') }) }));
const uid = `naghm-check-${Date.now()}`;
try {
  const custom = await auth.createCustomToken(uid);
  const r = await fetch(`https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken?key=${process.env.VITE_FIREBASE_API_KEY}`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: custom, returnSecureToken: true }) });
  const body = await r.json();
  if (!r.ok) throw new Error(body.error?.message || 'Web API key sign-in failed.');
  await auth.verifyIdToken(body.idToken, true);
  console.log('OK: service account, web API key and token verification.');
  const url = `http://127.0.0.1:${process.env.PORT || 3000}/api/me/dashboard`;
  const api = await fetch(url, { headers: { Authorization: `Bearer ${body.idToken}` } });
  console.log(api.ok ? 'OK: server accepted the real token and reached the database.' : `FAIL: server returned ${api.status}.`);
  if (!api.ok) process.exitCode = 1;
} catch (error) { console.error('FAIL:', error.message); process.exitCode = 1; }
finally { await auth.deleteUser(uid).catch(() => {}); }
