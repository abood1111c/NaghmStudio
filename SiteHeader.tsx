import { useEffect, useState } from 'react';
import { onAuthStateChanged } from 'firebase/auth';
import { auth } from './lib/firebase.ts';
const saved = window.localStorage.getItem('naghm-lang');
export const lang: 'ar' | 'en' = saved === 'en' || saved === 'ar' ? saved : navigator.language.startsWith('ar') ? 'ar' : 'en';
const LINKS = [['/','الرئيسية','Home'],['/explore','استكشف','Explore'],['/create','إنشاء موسيقى','Create'],['/library','مكتبة الأغاني','Library'],['/tools','الأدوات','Tools'],['/creators','المبدعين','Creators'],['/guide','التعليمات','Guide']];
export default function SiteHeader() {
  const ar = lang === 'ar';
  const [signedIn, setSignedIn] = useState(false);
  useEffect(() => onAuthStateChanged(auth, (u) => setSignedIn(Boolean(u))), []);
  const toggle = () => { window.localStorage.setItem('naghm-lang', ar ? 'en' : 'ar'); window.location.reload(); };
  return <div dir={ar ? 'rtl' : 'ltr'} className="flex flex-wrap items-center justify-between gap-3 border-b border-[#f2b84b]/40 px-4 py-2">
    <a href="/"><img src="/naghm-logo.png" alt="Naghm AI" width={1239} height={894} className="h-16 w-auto" /></a>
    <nav className="flex flex-wrap justify-center gap-1 rounded-full border border-white/10 bg-black/40 px-3 py-1">{LINKS.map(([h,a,e]) => <a key={h} href={h} className={`nav-chip ${window.location.pathname === h ? 'nav-chip-active' : ''}`}>{ar?a:e}</a>)}</nav>
    <div className="flex gap-2"><button className="nav-chip" onClick={toggle}>{ar?'English':'العربية'}</button>{!signedIn && !['/create','/edit','/library','/stems','/files'].includes(window.location.pathname) && <a className="gold-btn" href="/create">{ar?'تسجيل الدخول':'Sign in'}</a>}</div>
  </div>;
}
