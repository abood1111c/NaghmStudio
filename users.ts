import { eq } from 'drizzle-orm';
import { db } from './index.ts';
import { users } from './schema.ts';

export async function getOrCreateUser(uid: string, email: string, displayName?: string) {
  const cleanName = (displayName || '').trim().slice(0, 120);
  const [user] = await db.insert(users)
    .values({ uid, email, displayName: cleanName })
    .onConflictDoUpdate({
      target: users.uid,
      set: { email, ...(cleanName ? { displayName: cleanName } : {}) },
    })
    .returning();
  if (!user) throw new Error('Could not create or retrieve the account record.');
  return user;
}
