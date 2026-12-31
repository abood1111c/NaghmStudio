import { initializeApp, getApps, getApp, cert } from 'firebase-admin/app';
import { getAuth } from 'firebase-admin/auth';

const projectId = process.env['FIREBASE_PROJECT_ID'];
const clientEmail = process.env['FIREBASE_CLIENT_EMAIL'];
const privateKey = process.env['FIREBASE_PRIVATE_KEY']?.replace(/\\n/g, '\n');
const credential = clientEmail && privateKey
  ? cert({ projectId, clientEmail, privateKey })
  : undefined;
const adminApp = getApps().length
  ? getApp()
  : initializeApp({ projectId, ...(credential ? { credential } : {}) });

export const adminAuth = getAuth(adminApp);
