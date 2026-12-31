import SiteHeader, { lang } from './SiteHeader.tsx';
const ar = lang === 'ar';
// [href, label, left, top, width, height] in pixels of the 1672x941 design
const SPOTS: [string, string, number, number, number, number][] = [
  ['/', 'الرئيسية', 1195,18,125,46], ['/explore','أستكشف',1052,18,128,46], ['/create','إنشاء موسيقى',870,18,160,46],
  ['/library','مكتبة الأغاني',702,18,155,46], ['/tools','الأدوات',572,18,115,46], ['/creators','المبدعين',425,18,135,46],
  ['/create','تسجيل الدخول',79,20,154,39], ['/create','ابدأ الآن',1037,354,209,54],
  ['/creators','المبدعين',60,448,371,250], ['/tools','الأدوات',453,448,373,250], ['/library','مكتبة الأغاني',849,448,374,250], ['/create','إنشاء موسيقى',1245,448,366,250],
  ['/library','عرض الكل',55,728,110,28], ['/library','أحدث المشاريع',55,765,1563,90]];
const GUIDE = [['سجّل الدخول من صفحة الإنشاء.','Sign in on the Create page.'],['اكتب وصف الأغنية وكلماتها، ثم اختر اللهجة والمقام والمدة.','Describe the song, add lyrics, then pick dialect, maqam and length.'],['اضغط توليد وانتظر، ثم استمع من المكتبة. الحد 5 أغانٍ يومياً.','Generate, wait, then play it from the library. Limit: 5 songs per day.'],['من الأدوات يمكنك فصل الصوت عن الموسيقى.','Use Tools to separate vocals from music.'],['ارفع فقط ملفات تملك حق استخدامها.','Upload only audio you have the right to use.']];

export default function Pages({ path }: { path: string }) {
  document.documentElement.lang = lang; document.documentElement.dir = ar ? 'rtl' : 'ltr';
  const card = (href: string, title: string, text: string) => <a key={title} href={href} className="studio-panel rounded-3xl border p-8 text-center"><h2 className="text-2xl font-semibold text-[#f2b84b]">{title}</h2><p className="mt-3 leading-8">{text}</p></a>;
  const title = (a: string, e: string) => <h1 className="text-3xl font-semibold">{ar?a:e}</h1>;
  const replica = path === '/' && ar;
  const desktop = replica && <div className="hidden md:block">
    <div dir="ltr" className="relative mx-auto w-full" style={{ maxWidth: 1672 }}><img src="/home-ar.png" width={1672} height={941} className="block h-auto w-full" alt="نغم AI: حوّل الوصف النصي إلى أغنية خليجية وعربية" />
      {SPOTS.map(([href,label,x,y,w,h], i) => <a key={i} href={href} aria-label={label} className="hot" style={{ left:`${x/16.72}%`, top:`${y/9.41}%`, width:`${w/16.72}%`, height:`${h/9.41}%` }} />)}
    </div><p className="flex justify-center gap-6 p-4"><a href="/guide">التعليمات</a><button onClick={() => { window.localStorage.setItem('naghm-lang','en'); window.location.reload(); }}>English</button></p></div>;
  return <div className="naghm-app min-h-screen text-white">{desktop}<div className={replica ? 'md:hidden' : ''}><SiteHeader />
    <main className="mx-auto max-w-5xl space-y-6 p-6">
      <img src="/hero-studio.jpg" alt="" className="max-h-72 w-full rounded-3xl border border-[#f2b84b]/40 object-cover" />
      {path === '/guide' ? <>{title('طريقة الاستخدام','How to use Naghm')}<ol className="studio-panel list-decimal space-y-3 rounded-2xl border p-8 leading-8">{GUIDE.map(([a,e]) => <li key={e}>{ar?a:e}</li>)}</ol></>
      : path === '/tools' ? <>{title('الأدوات','Tools')}<div className="grid gap-5 md:grid-cols-3">{card('/stems',ar?'فصل المسارات':'Stem separation',ar?'افصل الغناء عن الموسيقى.':'Split vocals from music.')}{card('/edit',ar?'تحرير الأغنية':'Edit audio',ar?'أعد توزيع ملف أو أعد كتابة جزء منه.':'Cover a track or repaint a section.')}{card('/files',ar?'ملفاتي':'My files',ar?'ارفع ملفاتك الصوتية ونزّلها.':'Upload and download your audio.')}</div></>
      : path === '/explore' ? <>{title('استكشف','Explore')}<div className="grid gap-5 md:grid-cols-3">{card('/create',ar?'خليجي':'Khaleeji',ar?'إيقاع السامري مع العود.':'Samri rhythm with oud.')}{card('/create',ar?'حجازي':'Hijazi',ar?'مقام الحجاز بطابع أصيل.':'Hijaz maqam, traditional feel.')}{card('/create',ar?'عربي حديث':'Modern Arabic',ar?'توزيع معاصر بصوت رجالي أو نسائي.':'Contemporary arrangement, male or female voice.')}</div></>
      : path === '/creators' ? <>{title('المبدعين','Creators')}<p>{ar?'الملفات العامة للمبدعين غير متاحة بعد. أغانيك خاصة بك.':'Public creator profiles are not available yet. Your songs stay private.'}</p></>
      : <><h1 className="text-3xl font-bold leading-snug md:text-4xl">{ar?'حوّل الوصف النصي إلى أغنية خليجية وعربية متكاملة':'Turn a text description into a complete Gulf and Arabic song'}</h1><a className="gold-btn" href="/create">{ar?'ابدأ الآن':'Start now'}</a><div className="grid gap-4 sm:grid-cols-2">{card('/create',ar?'إنشاء موسيقى':'Create music',ar?'أبدع أغانيك الخاصة.':'Make your own songs.')}{card('/library',ar?'مكتبة الأغاني':'Song library',ar?'أغانيك المحفوظة.':'Your saved songs.')}{card('/tools',ar?'الأدوات':'Tools',ar?'فصل المسارات والتحرير.':'Stems and editing.')}{card('/guide',ar?'التعليمات':'Guide',ar?'طريقة الاستخدام.':'How it works.')}</div></>}
    </main></div></div>;
}
