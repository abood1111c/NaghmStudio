import SiteHeader from './SiteHeader.tsx';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { onAuthStateChanged, type User } from 'firebase/auth';
import { Activity, AudioLines, CheckCircle2, ChevronDown, CircleAlert, Download, FileAudio, HardDrive, Headphones, Languages, LoaderCircle, LogIn, LogOut, Music2, Pause, Play, RefreshCw, Scissors, Settings2, Sparkles, Upload, WandSparkles, X } from 'lucide-react';
import { auth, authFetch, logOut, signInWithGoogle } from './lib/firebase';
import TrainingPanel from './components/TrainingPanel';

type Locale = 'en' | 'ar';
type Tab = 'studio' | 'edit' | 'library' | 'stems' | 'library-files' | 'engines' | 'training';
type EngineState = { hardware?: { cuda_available?: boolean; cuda_device_count?: number; cuda_device_names?: string[] }; engines?: Record<string, any>; daily_song_limit?: number; quota_timezone?: string; error?: string };
type Song = { id: number; title: string; prompt: string; lyrics: string; dialect: string; maqam: string; rhythm: string; bpm: number; model: string; taskId: string | null; status: number; audioFile: string | null; audioUrl?: string | null; audioDownloadName?: string | null; durationSec?: number | null; errorMessage?: string | null; createdAt: string };
type AudioFile = { id: number; title: string; originalFilename: string; storedFilename: string; sizeBytes: number; durationSec: number; createdAt: string };
type Dashboard = { user: { credits: number }; songs: Song[]; audioFiles: AudioFile[]; dailyQuota?: { used: number; limit: number; remaining: number; day: string } };
type StemJob = { job_id: string; status: string; result?: { stems?: Array<{ filename: string; size_bytes: number; duration_sec: number }> }; error?: string };
type TrainedAdapter = { id: string; name: string; model_variant: string; created_at: string; weights_sha256: string; rank?: number | null };

const TAB_BY_PATH: Record<string, Tab> = { '/create':'studio','/edit':'edit','/library':'library','/stems':'stems','/files':'library-files','/admin/engines':'engines','/admin/training':'training' };

const STRINGS = {
  en: {
    studio: 'Studio', edit: 'Remix / edit', library: 'My songs', stems: 'Stem separation', files: 'Audio files', engines: 'Engines & setup',
    signIn: 'Sign in with Google', signOut: 'Sign out', title: 'Create a song', subtitle: 'Describe the music. The local models handle arrangement, vocals and audio rendering.',
    songTitle: 'Song title', prompt: 'Describe the song', promptHint: 'Mood, instruments, structure, tempo, vocal delivery and production details…',
    lyrics: 'Lyrics', lyricsHint: 'Add complete lyrics and section labels. Leave blank only for instrumental music.',
    dialect: 'Language / dialect', maqam: 'Maqam / mode', rhythm: 'Rhythm', bpm: 'BPM', duration: 'Duration', voice: 'Lead voice', engine: 'Generation engine',
    male: 'Male', female: 'Female', instrumental: 'Instrumental', auto: 'Automatic', generate: 'Generate song', generating: 'Submitting…',
    quota: 'Daily allowance', quotaNote: 'Five songs per account per Riyadh calendar day. Failed jobs are returned to the allowance.',
    recent: 'Recent generations', refresh: 'Refresh', pending: 'Processing', done: 'Ready', failed: 'Failed', play: 'Play', download: 'Download',
    noSongs: 'No songs yet. Your completed generations will appear here.', signInFirst: 'Sign in to generate and save songs to your private library.',
    readiness: 'Local engine readiness', cpu: 'CPU', gpu: 'NVIDIA GPU', storage: 'Storage', models: 'Model checkpoints', notReady: 'Not installed / not verified', ready: 'Ready',
    songBrief: 'Song brief', songBriefNote: 'Provide the musical direction and lyrics.', aiComposition: 'AI composition',
    noCheckpoint: 'No verified checkpoint detected.', hostDiagnostics: 'Host diagnostics', quotaTimezone: 'Quota timezone', dailyQuota: 'Daily quota',
    modelWeights: 'Model weights', notBundled: 'Not bundled in source ZIP', cudaUnavailable: 'CUDA unavailable', separatorStatus: 'Neural separation status', dailyQuotaValue: '5 songs / user / day',
    aceInfo: 'Long-form text-to-music / vocal generation', heartmulaInfo: 'Multilingual full-song generation', separatorInfo: 'Neural two-stem vocal / accompaniment separation',
    stemTitle: 'Separate audio stems', stemNote: 'Upload a mix. The server runs the configured neural source-separation model and returns verified WAV stems.',
    chooseFile: 'Choose audio file', separate: 'Separate stems', separating: 'Separating…', training: 'Training data', trainingNote: 'A real training run requires licensed recordings, speaker consent where applicable, and the model-specific preprocessed tensor dataset. This project archive did not include such data or trained weights.',
    upload: 'Upload file', remove: 'Remove', noFiles: 'No uploaded audio files.', engineDisclaimer: 'No model weights were included in the supplied archives. The app reports engines as unavailable until genuine checkpoints are installed and verified.',
    languageAuto: 'The interface follows your browser language and uses your system region/time zone as a fallback. Arabic uses RTL; other locales use English LTR.',
    description: 'Professional local AI music production', localOnly: 'Local inference only', seconds: 'seconds', minutes: 'minutes',
    error: 'Something went wrong', signedOut: 'Signed out', uploadPrompt: 'Select a WAV, MP3, FLAC, M4A or OGG file.',
    voiceNotice: 'Do not imitate a named artist or clone a voice without explicit documented permission.',
    queued: 'Queued', cancel: 'Close', jobs: 'Jobs', tags: 'Style direction', language: 'Vocal language',
    editTitle: 'Edit or remake an audio track', editNote: 'Upload a track and send a local ACE-Step editing task. The source is kept in a temporary job folder and removed after processing.', sourceAudio: 'Source audio', editMode: 'Edit mode', cover: 'Cover / reinterpret', repaint: 'Repaint a time range', complete: 'Continue / complete', editInstruction: 'Describe the new arrangement or the exact change', editInstructionHint: 'Example: preserve the vocal melody, replace the backing with a modern Khaleeji ensemble and warm oud…', editLyrics: 'Replacement or continuation lyrics', editSubmit: 'Process audio', editWorking: 'Submitting edit…', coverStrength: 'Source preservation', repaintStart: 'Start time (seconds)', repaintEnd: 'End time (seconds)', twoStems: '2 stems · Vocals + instrumental',
    trainingNav: 'Model training', trainingPageTitle: 'Model training', trainingPageNote: 'Operator workflow for licensed audio data, official preprocessing and ACE-Step adapter training.',
    autoDetectLanguage: 'Auto detect', languageArabic: 'Arabic', languageEnglish: 'English', languageChinese: 'Chinese', languageJapanese: 'Japanese', languageSpanish: 'Spanish', languageFrench: 'French', languageGerman: 'German', languageItalian: 'Italian', languagePortuguese: 'Portuguese', languageKorean: 'Korean', languageHindi: 'Hindi', languageRussian: 'Russian', languageTurkish: 'Turkish',
    adapter: 'Trained music style', baseAdapter: 'Base ACE-Step model', adapterUnavailable: 'No verified trained adapters yet', adapterApiUnsupported: 'This ACE-Step REST installation does not expose adapter loading. Only the base model can be used.', adapterHint: 'Choose a verified trained adapter. The selected LoRA is loaded into ACE-Step before generation.',
    languageHeading: 'Language', editEngineCaption: 'ACE-Step 1.5 · local source-audio edit workflow', requiresXLBase: 'Requires XL-Base', editPrerequisite: 'ACE-Step edit modes require a verified local ACE-Step model and source audio readable by the local server. Editing jobs count toward the five-song daily quota.',
    officialTaskModes: 'Official task modes', coverTaskDescription: 'Reinterpret the uploaded track with a new prompt and cover-strength control.', repaintTaskDescription: 'Regenerate a selected time range in seconds while retaining surrounding context.', completeTaskDescription: 'Continue or complete an existing source track.', audioRightsNotice: 'Use audio you own or are licensed to edit. Do not imitate a named artist or clone a voice without documented permission.',
    separatorEngineCaption: 'Audio separator · BS-RoFormer', separationProfile: 'Neural separation profile', separationProfileValue: 'BS-RoFormer · Vocals + instrumental (2 stems)', jobLabel: 'Job', realCheckpointNote: 'A genuine model checkpoint is required. BS-RoFormer two-stem separates vocals from accompaniment; it does not isolate individual instruments. No filter-based approximation is used.',
    privateAudioLibrary: 'Private audio library', privateAudioDescription: 'Original audio is stored under your account.', trainingStatusReady: 'Ready', trainingStatusNotReady: 'Not ready', uploadedToLibrary: 'Audio file uploaded to your private library.',
    localTaskQueued: 'Generation job queued on the local music worker.', localEditQueued: 'Audio edit queued on the local ACE-Step engine.', trainingAccessDenied: 'Training access could not be verified.',

  },
  ar: {
    studio: 'الاستوديو', edit: 'إعادة توزيع / تحرير', library: 'أغنياتي', stems: 'فصل المسارات', files: 'الملفات الصوتية', engines: 'المحركات والإعدادات',
    signIn: 'الدخول عبر Google', signOut: 'تسجيل الخروج', title: 'أنشئ أغنية', subtitle: 'صف العمل الموسيقي، وتتولى النماذج المحلية التوزيع والغناء وإنتاج الملف الصوتي.',
    songTitle: 'عنوان الأغنية', prompt: 'وصف الأغنية', promptHint: 'المزاج، الآلات، البنية، السرعة، أسلوب الغناء وتفاصيل الإنتاج…',
    lyrics: 'الكلمات', lyricsHint: 'أدخل الكلمات كاملة مع وسوم المقاطع. اتركها فارغة للموسيقى الآلية فقط.',
    dialect: 'اللغة / اللهجة', maqam: 'المقام / النمط', rhythm: 'الإيقاع', bpm: 'السرعة BPM', duration: 'المدة', voice: 'الصوت الرئيسي', engine: 'محرك التوليد',
    male: 'رجالي', female: 'نسائي', instrumental: 'موسيقى آلية', auto: 'تلقائي', generate: 'توليد الأغنية', generating: 'جارٍ الإرسال…',
    quota: 'الحصة اليومية', quotaNote: 'خمس أغانٍ لكل حساب في يوم الرياض. تتم إعادة الأغنية الفاشلة إلى الحصة.',
    recent: 'الأعمال الأخيرة', refresh: 'تحديث', pending: 'قيد المعالجة', done: 'جاهزة', failed: 'فشلت', play: 'تشغيل', download: 'تنزيل',
    noSongs: 'لا توجد أغانٍ بعد. ستظهر هنا الأعمال التي تم توليدها.', signInFirst: 'سجّل الدخول لتوليد الأغاني وحفظها في مكتبتك الخاصة.',
    readiness: 'جاهزية المحركات المحلية', cpu: 'المعالج', gpu: 'بطاقة NVIDIA', storage: 'التخزين', models: 'أوزان النماذج', notReady: 'غير مثبّت / لم يتم التحقق', ready: 'جاهز',
    songBrief: 'ملخص الأغنية', songBriefNote: 'قدّم التوجيه الموسيقي والكلمات.', aiComposition: 'تأليف بالذكاء الاصطناعي',
    noCheckpoint: 'لم يتم اكتشاف أوزان نموذج موثّقة.', hostDiagnostics: 'تشخيصات الخادم', quotaTimezone: 'توقيت حساب الحصة', dailyQuota: 'الحصة اليومية',
    modelWeights: 'أوزان النماذج', notBundled: 'غير مضمنة في حزمة المصدر', cudaUnavailable: 'CUDA غير متوفر', separatorStatus: 'حالة الفصل العصبي', dailyQuotaValue: '5 أغانٍ لكل مستخدم يومياً',
    aceInfo: 'توليد موسيقى وغناء من الوصف النصي للقطع الطويلة', heartmulaInfo: 'توليد أغانٍ كاملة متعدد اللغات', separatorInfo: 'فصل عصبي لمسارين: الغناء والمصاحبة',
    stemTitle: 'فصل مسارات الملف الصوتي', stemNote: 'ارفع ملفاً مختلطاً، وسيشغّل الخادم نموذج الفصل العصبي المحدد ويعيد ملفات WAV تم التحقق منها.',
    chooseFile: 'اختر ملفاً صوتياً', separate: 'فصل المسارات', separating: 'جارٍ الفصل…', training: 'بيانات التدريب', trainingNote: 'التدريب الحقيقي يتطلب تسجيلات مرخّصة، وموافقة صاحب الصوت عند انطباقها، ومجموعة tensors معالجة مسبقاً حسب المحرك. الملفات المرفقة لا تحتوي هذه البيانات أو أوزاناً مدرّبة.',
    upload: 'رفع ملف', remove: 'حذف', noFiles: 'لا توجد ملفات صوتية مرفوعة.', engineDisclaimer: 'لم تتضمن الأرشيفات المرفقة أوزان نماذج. ستظهر المحركات غير متاحة حتى تثبيت أوزان أصلية والتحقق منها.',
    languageAuto: 'تتبع الواجهة لغة المتصفح، وتستخدم المنطقة الزمنية للنظام كخيار احتياطي. العربية تستخدم RTL وبقية اللغات تستخدم الإنجليزية LTR.',
    description: 'إنتاج موسيقي احترافي بالذكاء الاصطناعي المحلي', localOnly: 'تشغيل محلي فقط', seconds: 'ثانية', minutes: 'دقيقة',
    error: 'حدث خطأ', signedOut: 'تم تسجيل الخروج', uploadPrompt: 'اختر ملف WAV أو MP3 أو FLAC أو M4A أو OGG.',
    voiceNotice: 'يُمنع تقليد فنان محدد أو استنساخ صوت دون إذن صريح وموثق.',
    queued: 'في قائمة الانتظار', cancel: 'إغلاق', jobs: 'المهام', tags: 'اتجاه الأسلوب', language: 'لغة الغناء',
    editTitle: 'تحرير أغنية أو إعادة توزيعها', editNote: 'ارفع ملفاً صوتياً وأرسل مهمة تحرير إلى ACE-Step المحلي. يُحفظ المصدر في مجلد مؤقت معزول ويحذف بعد انتهاء المعالجة.', sourceAudio: 'الملف الصوتي الأصلي', editMode: 'نوع التحرير', cover: 'إعادة أداء / توزيع', repaint: 'إعادة توليد جزء زمني', complete: 'إكمال / متابعة', editInstruction: 'صف التوزيع الجديد أو التعديل المطلوب', editInstructionHint: 'مثال: حافظ على اللحن الصوتي، واستبدل التوزيع بفرقة خليجية عصرية وعود دافئ…', editLyrics: 'كلمات بديلة أو كلمات للاستكمال', editSubmit: 'تنفيذ التحرير', editWorking: 'جارٍ إرسال مهمة التحرير…', coverStrength: 'مقدار الحفاظ على المصدر', repaintStart: 'بداية التعديل (ثانية)', repaintEnd: 'نهاية التعديل (ثانية)', twoStems: 'مساران · غناء وموسيقى',
    trainingNav: 'تدريب النموذج', trainingPageTitle: 'تدريب النموذج', trainingPageNote: 'مسار مخصص للمشغّل لاستيراد بيانات صوتية مرخّصة ومعالجتها وتدريب محول ACE-Step.',
    autoDetectLanguage: 'اكتشاف تلقائي', languageArabic: 'العربية', languageEnglish: 'الإنجليزية', languageChinese: 'الصينية', languageJapanese: 'اليابانية', languageSpanish: 'الإسبانية', languageFrench: 'الفرنسية', languageGerman: 'الألمانية', languageItalian: 'الإيطالية', languagePortuguese: 'البرتغالية', languageKorean: 'الكورية', languageHindi: 'الهندية', languageRussian: 'الروسية', languageTurkish: 'التركية',
    adapter: 'أسلوب النموذج المدرّب', baseAdapter: 'نموذج ACE-Step الأساسي', adapterUnavailable: 'لا توجد محوّلات مدرّبة وموثّقة بعد', adapterApiUnsupported: 'نسخة ACE-Step REST الحالية لا تعرض واجهة تحميل المحوّلات؛ يمكن استخدام النموذج الأساسي فقط.', adapterHint: 'اختر محوّلاً مدرّباً وموثّقاً. سيُحمّل محوّل LoRA المحدد في ACE-Step قبل التوليد.',
    languageHeading: 'اللغة', editEngineCaption: 'ACE-Step 1.5 · مسار محلي لتحرير الملف الصوتي', requiresXLBase: 'يتطلب نموذج XL-Base', editPrerequisite: 'تتطلب أوضاع تحرير ACE-Step نموذجاً محلياً موثّقاً وملفاً صوتياً يستطيع الخادم قراءته. تُحتسب مهام التحرير ضمن الحصة اليومية البالغة خمس أغانٍ.',
    officialTaskModes: 'أوضاع المهام الرسمية', coverTaskDescription: 'إعادة تقديم الملف المرفوع بتوجيه جديد مع إمكانية ضبط مقدار الحفاظ على المصدر.', repaintTaskDescription: 'إعادة توليد نطاق زمني محدد بالثواني مع الحفاظ على السياق المحيط.', completeTaskDescription: 'متابعة الملف الصوتي الأصلي أو إكماله.', audioRightsNotice: 'استخدم الملفات التي تملكها أو تملك ترخيصاً لتحريرها. لا تقلّد فناناً محدداً أو تستنسخ صوتاً دون إذن موثّق.',
    separatorEngineCaption: 'فصل صوتي · BS-RoFormer', separationProfile: 'ملف الفصل العصبي', separationProfileValue: 'BS-RoFormer · غناء ومصاحبة (مساران)', jobLabel: 'المهمة', realCheckpointNote: 'يتطلب الفصل أوزان نموذج أصلية. يفصل BS-RoFormer الغناء عن المصاحبة إلى مسارين، ولا يعزل كل آلة منفردة. لا تُستخدم بدائل تعتمد على المرشحات الصوتية.',
    privateAudioLibrary: 'مكتبتي الصوتية الخاصة', privateAudioDescription: 'تُحفظ الملفات الصوتية الأصلية ضمن حسابك.', trainingStatusReady: 'جاهز', trainingStatusNotReady: 'غير جاهز', uploadedToLibrary: 'تم رفع الملف الصوتي إلى مكتبتك الخاصة.',
    localTaskQueued: 'تمت إضافة مهمة التوليد إلى عامل الموسيقى المحلي.', localEditQueued: 'تمت إضافة مهمة التحرير إلى محرك ACE-Step المحلي.', trainingAccessDenied: 'تعذر التحقق من صلاحية الوصول إلى التدريب.',

  },
} as const;

function detectLocale(): Locale {
  const saved = window.localStorage.getItem('naghm-lang');
  if (saved === 'ar' || saved === 'en') return saved;
  const preferences = (navigator.languages?.length ? navigator.languages : [navigator.language || 'en'])
    .map((value) => value.toLowerCase());
  if (preferences.some((value) => value.startsWith('ar'))) return 'ar';

  // Respect explicit browser language first; when it is not Arabic, use the OS locale region/time zone as a fallback.
  const arabicRegions = new Set(['sa', 'ae', 'kw', 'qa', 'bh', 'om', 'ye', 'iq', 'jo', 'lb', 'sy', 'ps', 'eg', 'sd', 'ly', 'tn', 'dz', 'ma', 'mr', 'so', 'dj', 'km']);
  if (preferences.some((value) => arabicRegions.has(value.split('-')[1] || ''))) return 'ar';
  let timeZone = '';
  try { timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch { /* use browser language fallback */ }
  if (/^(Asia\/(Riyadh|Kuwait|Qatar|Bahrain|Dubai|Muscat|Aden|Baghdad|Amman|Beirut|Damascus|Gaza|Hebron)|Africa\/(Cairo|Khartoum|Tripoli|Tunis|Algiers|Casablanca|Rabat|El_Aaiun|Djibouti|Mogadishu))$/.test(timeZone)) return 'ar';
  return 'en';
}

function formatDuration(seconds?: number | null) {
  if (!seconds || !Number.isFinite(seconds)) return '—';
  const mins = Math.floor(seconds / 60);
  const secs = Math.round(seconds % 60).toString().padStart(2, '0');
  return `${mins}:${secs}`;
}

function formatBytes(bytes: number) {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export default function App() {
  const locale = useMemo(detectLocale, []);
  const t = STRINGS[locale];
  const rtl = locale === 'ar';
  const [tab, setTab] = useState<Tab>(() => TAB_BY_PATH[window.location.pathname] ?? 'studio');
  const [user, setUser] = useState<User | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [trainingAdmin, setTrainingAdmin] = useState(false);
  const [adminChecked, setAdminChecked] = useState(false);
  useEffect(() => {
    const onPop = () => setTab(TAB_BY_PATH[window.location.pathname] ?? 'studio');
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [engines, setEngines] = useState<EngineState | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ type: 'error' | 'success' | 'info'; text: string } | null>(null);
  const [title, setTitle] = useState('Midnight on the Gulf');
  const [prompt, setPrompt] = useState('A polished contemporary Khaleeji pop song with warm oud, qanun accents, rich bass, subtle mirwas percussion, cinematic intro, expressive melodic male lead, layered chorus, clear natural mix and mastered studio finish.');
  const [lyrics, setLyrics] = useState('[Intro]\n\n[Verse 1]\nيا ليل خبرني عن الشوق وينه\nوالبحر شاهد على وعد المحبة\n\n[Chorus]\nيا زين صوتك لا سرى في مسامعي\nيرجع زمانٍ كان للقلب فرحة\n\n[Verse 2]\n');
  const [dialect, setDialect] = useState('Khaleeji Arabic');
  const [maqam, setMaqam] = useState('Hijaz');
  const [rhythm, setRhythm] = useState('Samri');
  const [bpm, setBpm] = useState(100);
  const [duration, setDuration] = useState(240);
  const [voice, setVoice] = useState<'male' | 'female' | 'instrumental'>('male');
  const [engine, setEngine] = useState<'auto' | 'acestep' | 'heartmula'>('auto');
  const [adapterId, setAdapterId] = useState('');
  const [trainedAdapters, setTrainedAdapters] = useState<TrainedAdapter[]>([]);
  const [adapterApiSupported, setAdapterApiSupported] = useState(false);
  const [adapterCatalogNote, setAdapterCatalogNote] = useState('');
  const [language, setLanguage] = useState('unknown');
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [stemJob, setStemJob] = useState<StemJob | null>(null);
  const [stemBusy, setStemBusy] = useState(false);
  const [separationFile, setSeparationFile] = useState<File | null>(null);
  const [separationProfile] = useState<'two_stem'>('two_stem');
  const [editFile, setEditFile] = useState<File | null>(null);
  const [editMode, setEditMode] = useState<'cover' | 'repaint' | 'complete'>('cover');
  const [editPrompt, setEditPrompt] = useState('Create a fresh arrangement while respecting the uploaded source. Do not imitate any named artist.');
  const [editLyrics, setEditLyrics] = useState('');
  const [repaintStart, setRepaintStart] = useState(0);
  const [repaintEnd, setRepaintEnd] = useState(30);
  const [coverStrength, setCoverStrength] = useState(0.8);
  const [editBusy, setEditBusy] = useState(false);
  const [audioBusy, setAudioBusy] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const refreshDashboard = useCallback(async () => {
    if (!auth.currentUser) return;
    const response = await authFetch('/api/me/dashboard');
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || 'Unable to load dashboard.');
    setDashboard(body);
  }, []);

  const refreshEngines = useCallback(async () => {
    try {
      const response = await fetch('/api/engines/public', { headers: { Accept: 'application/json' } });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || `Engine diagnostics returned HTTP ${response.status}.`);
      setEngines({ hardware: { cuda_available: false, cuda_device_count: 0, cuda_device_names: [] }, ...body });
    } catch (error) {
      setEngines({
        hardware: { cuda_available: false, cuda_device_count: 0, cuda_device_names: [] },
        engines: {},
        error: error instanceof Error ? error.message : 'Engine diagnostics are unavailable.',
      });
    }
  }, []);

  useEffect(() => {
    document.documentElement.lang = locale;
    document.documentElement.dir = rtl ? 'rtl' : 'ltr';
    document.documentElement.classList.add('dark');
    const unsubscribe = onAuthStateChanged(auth, (current) => {
      setUser(current);
      setAuthReady(true);
      if (current) void refreshDashboard().catch((error) => setNotice({ type: 'error', text: error.message }));
      else setDashboard(null);
    });
    void refreshEngines();
    return () => unsubscribe();
  }, [locale, refreshDashboard, refreshEngines, rtl]);

  const refreshTrainedAdapters = useCallback(async () => {
    if (!user) {
      setTrainedAdapters([]);
      setAdapterApiSupported(false);
      setAdapterCatalogNote('');
      setAdapterId('');
      return;
    }
    const response = await authFetch('/api/adapters');
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || 'Trained adapter catalog is unavailable.');
    const available = Array.isArray(body.adapters) ? body.adapters as TrainedAdapter[] : [];
    setTrainedAdapters(available);
    setAdapterApiSupported(Boolean(body.inference_api_supported));
    setAdapterCatalogNote(String(body.note || ''));
    setAdapterId((current) => current && !available.some((item) => item.id === current) ? '' : current);
  }, [user]);

  useEffect(() => {
    void refreshTrainedAdapters().catch((error) => {
      setTrainedAdapters([]);
      setAdapterApiSupported(false);
      setAdapterCatalogNote(error instanceof Error ? error.message : 'Trained adapter catalog is unavailable.');
    });
  }, [refreshTrainedAdapters]);

  useEffect(() => {
    if (!user) { setTrainingAdmin(false); setAdminChecked(authReady); return; }
    setAdminChecked(false);
    let active = true;
    void authFetch('/api/training/access').then((response) => response.json()).then((body) => {
      if (active) { setTrainingAdmin(Boolean(body.allowed)); setAdminChecked(true); }
    }).catch(() => { if (active) { setTrainingAdmin(false); setAdminChecked(true); } });
    return () => { active = false; };
  }, [user, authReady]);

  useEffect(() => {
    if (adminChecked && !trainingAdmin && (tab === 'training' || tab === 'engines')) setTab('studio');
  }, [adminChecked, trainingAdmin, tab]);

  useEffect(() => {
    const pending = dashboard?.songs?.filter((song) => song.status === 0 && song.taskId) ?? [];
    if (!pending.length || !user) return;
    const timer = window.setInterval(() => {
      void Promise.all(pending.map((song) => authFetch(`/api/songs/${song.id}/poll`, { method: 'POST' }).catch(() => null)))
        .then(() => refreshDashboard().catch(() => undefined));
    }, 5000);
    return () => window.clearInterval(timer);
  }, [dashboard?.songs, refreshDashboard, user]);

  useEffect(() => {
    if (!stemJob || !['queued', 'running'].includes(stemJob.status)) return;
    const timer = window.setInterval(() => {
      void authFetch(`/api/stems/${stemJob.job_id}`).then(async (response) => {
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(body.error || 'Stem status is unavailable.');
        setStemJob(body);
      }).catch((error) => setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error }));
    }, 2500);
    return () => window.clearInterval(timer);
  }, [stemJob]);

  const doGenerate = async () => {
    if (!user) {
      try { await signInWithGoogle(); } catch (error) { setNotice({ type: 'error', text: error instanceof Error ? error.message : 'Sign-in failed.' }); }
      return;
    }
    setBusy(true); setNotice(null);
    try {
      const response = await authFetch('/api/songs/generate', {
        method: 'POST',
        body: JSON.stringify({ title, prompt, lyrics, dialect, maqam, rhythm, bpm, durationSec: duration, voice, engine: adapterId ? 'acestep' : engine, adapterId: adapterId || null, language }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Generation request failed.');
      await refreshDashboard();
      setNotice({ type: 'success', text: t.localTaskQueued });
      setTab('library');
    } catch (error) {
      setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error });
      await refreshDashboard().catch(() => undefined);
    } finally { setBusy(false); }
  };

  const startEdit = async () => {
    if (!editFile) return;
    if (!user) { setNotice({ type: 'error', text: t.signInFirst }); return; }
    setEditBusy(true); setNotice(null);
    try {
      const form = new FormData();
      form.append('file', editFile);
      form.append('title', `${editFile.name.replace(/\.[^.]+$/, '')} — ${editMode}`.slice(0, 140));
      form.append('prompt', editPrompt);
      form.append('lyrics', editLyrics);
      form.append('dialect', dialect);
      form.append('maqam', maqam);
      form.append('rhythm', rhythm);
      form.append('bpm', String(bpm));
      form.append('language', language === 'unknown' ? (locale === 'ar' ? 'ar' : 'en') : language);
      form.append('voice', voice);
      form.append('taskType', editMode);
      form.append('repaintingStart', String(repaintStart));
      form.append('repaintingEnd', String(repaintEnd));
      form.append('audioCoverStrength', String(coverStrength));
      const response = await authFetch('/api/songs/edit', { method: 'POST', body: form });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Audio editing request failed.');
      await refreshDashboard();
      setNotice({ type: 'success', text: t.localEditQueued });
      setTab('library');
    } catch (error) {
      setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error });
      await refreshDashboard().catch(() => undefined);
    } finally { setEditBusy(false); }
  };

  const startSeparation = async () => {
    if (!separationFile) return;
    if (!user) { setNotice({ type: 'error', text: t.signInFirst }); return; }
    setStemBusy(true); setStemJob(null); setNotice(null);
    try {
      const form = new FormData(); form.append('file', separationFile); form.append('profile', separationProfile);
      const response = await authFetch('/api/stems/separate', { method: 'POST', body: form });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || data.error || 'Stem separation service is not ready.');
      setStemJob(data);
    } catch (error) { setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error }); }
    finally { setStemBusy(false); }
  };

  const downloadStem = async (filename: string) => {
    if (!stemJob) return;
    try {
      const response = await authFetch(`/api/stems/${stemJob.job_id}/${encodeURIComponent(filename)}`);
      if (!response.ok) throw new Error('Stem download failed.');
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a'); anchor.href = url; anchor.download = filename; document.body.appendChild(anchor); anchor.click(); anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error });
    }
  };

  const deleteStemJob = async () => {
    if (!stemJob || ['queued', 'running'].includes(stemJob.status)) return;
    const response = await authFetch(`/api/stems/${stemJob.job_id}`, { method: 'DELETE' });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || 'Stem job deletion failed.');
    setStemJob(null);
    setSeparationFile(null);
  };

  const uploadAudioFile = async () => {
    if (!uploadFile) return;
    setAudioBusy(true);
    try {
      const data = new FormData(); data.append('file', uploadFile);
      const response = await authFetch('/api/audio-files', { method: 'POST', body: data });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || 'Upload failed.');
      await refreshDashboard(); setUploadFile(null);
      setNotice({ type: 'success', text: t.uploadedToLibrary });
    } catch (error) { setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error }); }
    finally { setAudioBusy(false); }
  };

  const downloadAudioFile = async (id: number, originalFilename: string) => {
    try {
      const response = await authFetch(`/api/audio-files/${id}/download`);
      if (!response.ok) throw new Error('Could not download audio file.');
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = originalFilename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error });
    }
  };

  const deleteAudioFile = async (id: number) => {
    try {
      const response = await authFetch(`/api/audio-files/${id}`, { method: 'DELETE' });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || 'Could not delete audio file.');
      await refreshDashboard();
    } catch (error) {
      setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error });
    }
  };

  const deleteSong = async (id: number) => {
    try {
      const response = await authFetch(`/api/songs/${id}`, { method: 'DELETE' });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || 'Could not delete this song.');
      await refreshDashboard();
    } catch (error) {
      setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error });
    }
  };

  const q = dashboard?.dailyQuota || { used: 0, limit: 5, remaining: 5 };
  const engineList = engines?.engines || {};

  return (
    <div className="naghm-app min-h-screen bg-[#020814] text-[#e9edf4]" dir={rtl ? 'rtl' : 'ltr'}>
      <SiteHeader />
      <header className="z-30 border-b border-white/[0.07] bg-[#020814]/90 backdrop-blur-xl">
        <div className="mx-auto flex max-w-[1500px] items-center justify-between gap-4 px-5 py-4 lg:px-8">
          <nav className="hidden items-center gap-1 rounded-2xl border border-white/[0.07] bg-white/[0.025] p-1 lg:flex">
            {(['studio','edit','library','stems','library-files', ...(trainingAdmin ? ['engines' as Tab, 'training' as Tab] : [])] as Tab[]).map((item) => {
              const labels: Record<Tab,string> = { studio: t.studio, edit: t.edit, library: t.library, stems: t.stems, 'library-files': t.files, engines: t.engines, training: locale==='ar'?'تدريب المحرك':'Model training' };
              const Icon = item === 'studio' ? WandSparkles : item === 'edit' ? FileAudio : item === 'library' ? Music2 : item === 'stems' ? Scissors : item === 'library-files' ? FileAudio : item === 'training' ? Activity : Settings2;
              return <button key={item} onClick={() => { setTab(item); window.history.pushState(null, '', Object.keys(TAB_BY_PATH).find((p) => TAB_BY_PATH[p] === item)!); }} className={`nav-chip ${tab === item ? 'nav-chip-active' : ''}`}><Icon size={15}/>{labels[item]}</button>;
            })}
          </nav>
          <div className="flex shrink-0 items-center gap-2">
            <div className="hidden rounded-xl border border-white/[0.07] px-3 py-2 text-xs text-slate-400 sm:block"><span className="inline-flex items-center gap-1.5"><span className="h-1.5 w-1.5 rounded-full bg-emerald-400"/>{t.localOnly}</span></div>
            {authReady && (user ? <button className="icon-button" title={t.signOut} onClick={() => void logOut().catch((error) => setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error }))}><LogOut size={17}/></button> : <button className="sign-in-button" onClick={() => void signInWithGoogle().catch((error) => setNotice({ type:'error', text: error instanceof Error ? error.message : t.error }))}><LogIn size={15}/><span className="hidden sm:inline">{t.signIn}</span></button>)}
          </div>
        </div>
        <div className="flex gap-1 overflow-x-auto border-t border-white/[0.05] px-4 py-2 lg:hidden">
          {(['studio','edit','library','stems','library-files', ...(trainingAdmin ? ['engines' as Tab, 'training' as Tab] : [])] as Tab[]).map((item) => <button key={item} onClick={() => { setTab(item); window.history.pushState(null, '', Object.keys(TAB_BY_PATH).find((p) => TAB_BY_PATH[p] === item)!); }} className={`nav-chip whitespace-nowrap ${tab === item ? 'nav-chip-active' : ''}`}>{({studio:t.studio,edit:t.edit,library:t.library,stems:t.stems,'library-files':t.files,engines:t.engines,training:t.trainingNav} as Record<Tab,string>)[item]}</button>)}
        </div>
      </header>

      <main className="mx-auto max-w-[1500px] px-5 pb-24 pt-8 lg:px-8">
        <div className="mb-7 flex flex-wrap items-end justify-between gap-4">
          <div><div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[.22em] text-blue-300/80"><Sparkles size={13}/>{t.description}</div><h1 className="text-3xl font-semibold tracking-tight md:text-[38px]">{tab === 'studio' ? t.title : ({edit:t.editTitle,library:t.library,stems:t.stemTitle,'library-files':t.files,engines:t.engines,training:t.trainingPageTitle} as Record<string,string>)[tab]}</h1><p className="mt-2 max-w-2xl text-sm leading-6 text-slate-400">{tab === 'studio' ? t.subtitle : tab === 'engines' ? t.engineDisclaimer : tab === 'stems' ? t.stemNote : tab === 'edit' ? t.editNote : tab === 'training' ? t.trainingPageNote : t.languageAuto}</p></div>
          <div className="quota-card"><div className="flex items-center justify-between gap-5"><span className="text-xs text-slate-400">{t.quota}</span><span className="font-mono text-sm font-semibold text-white">{q.remaining}/{q.limit}</span></div><div className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/10"><div className="h-full rounded-full bg-gradient-to-r from-blue-400 to-blue-500" style={{width:`${Math.min(100,q.used/q.limit*100)}%`}}/></div><div className="mt-2 text-[10px] text-slate-500">{t.quotaNote}</div></div>
        </div>

        {notice && <div className={`mb-6 flex items-start gap-3 rounded-2xl border px-4 py-3 text-sm ${notice.type === 'error' ? 'border-rose-400/20 bg-rose-400/[0.06] text-rose-200' : notice.type === 'success' ? 'border-emerald-400/20 bg-emerald-400/[0.06] text-emerald-200' : 'border-blue-400/20 bg-blue-400/[0.06] text-blue-100'}`}><CircleAlert size={17} className="mt-0.5 shrink-0"/><span className="flex-1">{notice.text}</span><button onClick={() => setNotice(null)}><X size={15}/></button></div>}

        {tab === 'studio' && <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_330px]">
          <section className="studio-panel">
            <div className="mb-6 flex items-center justify-between"><div><h2 className="text-base font-semibold">{t.songBrief}</h2><p className="mt-1 text-xs text-slate-500">{t.songBriefNote}</p></div><span className="soft-tag"><Sparkles size={12}/> {t.aiComposition}</span></div>
            <div className="grid gap-4 md:grid-cols-2">
              <label className="field-wrap md:col-span-2"><span>{t.songTitle}</span><input value={title} onChange={(e) => setTitle(e.target.value)} className="field" maxLength={140}/></label>
              <label className="field-wrap md:col-span-2"><span>{t.prompt}</span><textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} className="field min-h-[128px] resize-y" placeholder={t.promptHint}/></label>
              <label className="field-wrap md:col-span-2"><span>{t.lyrics}</span><textarea value={lyrics} onChange={(e) => setLyrics(e.target.value)} className="field min-h-[180px] resize-y leading-7" placeholder={t.lyricsHint}/></label>
            </div>
            <div className="my-6 border-t border-white/[0.07]"/>
            <div className="mb-4 flex items-center gap-2 text-sm font-semibold"><Settings2 size={16} className="text-blue-300"/>{t.tags}</div>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <label className="field-wrap"><span>{t.dialect}</span><select className="field" value={dialect} onChange={(e) => setDialect(e.target.value)}>{['Khaleeji Arabic','Saudi Arabic','Najdi Arabic','Hijazi Arabic','Kuwaiti Arabic','Bahraini Arabic','Qatari Arabic','Emirati Arabic','Omani Arabic','Yemeni Arabic','Iraqi Arabic','Egyptian Arabic','Levantine Arabic','Modern Standard Arabic','English','Spanish','French','German','Italian','Portuguese','Japanese','Korean','Hindi','Russian','Turkish','Other'].map(x=><option key={x}>{x}</option>)}</select></label>
              <label className="field-wrap"><span>{t.maqam}</span><select className="field" value={maqam} onChange={(e) => setMaqam(e.target.value)}>{['Hijaz','Bayati','Rast','Nahawand','Saba','Kurd','Ajam','Auto / Western harmony'].map(x=><option key={x}>{x}</option>)}</select></label>
              <label className="field-wrap"><span>{t.rhythm}</span><select className="field" value={rhythm} onChange={(e) => setRhythm(e.target.value)}>{['Samri','Khabeiti','Dossary','Yamani','Khaliji pop','Maqsoum','Wahda','Rock','Pop','Electronic','Ballad','Free rhythm'].map(x=><option key={x}>{x}</option>)}</select></label>
              <label className="field-wrap"><span>{t.bpm}</span><input className="field" type="number" min={30} max={300} value={bpm} onChange={(e) => setBpm(Math.max(30,Math.min(300,Number(e.target.value))))}/></label>
              <label className="field-wrap"><span>{t.duration}</span><select className="field" value={duration} onChange={(e) => setDuration(Number(e.target.value))}>{[30,60,90,120,180,240,270,300,360,420,480,540,600].map(v=><option value={v} key={v}>{v>=60?`${v/60} ${t.minutes}`:`${v} ${t.seconds}`}</option>)}</select></label>
              <label className="field-wrap"><span>{t.voice}</span><select className="field" value={voice} onChange={(e) => setVoice(e.target.value as typeof voice)}><option value="male">{t.male}</option><option value="female">{t.female}</option><option value="instrumental">{t.instrumental}</option></select></label>
              <label className="field-wrap"><span>{t.engine}</span><select className="field" value={engine} onChange={(e) => { const nextEngine = e.target.value as typeof engine; setEngine(nextEngine); if (nextEngine === 'heartmula') setAdapterId(''); }}><option value="auto">{t.auto}</option><option value="heartmula">HeartMuLa</option><option value="acestep">ACE-Step 1.5</option></select></label>
              <label className="field-wrap"><span>{t.adapter}</span><select className="field" value={adapterId} onChange={(e) => { const nextAdapter = e.target.value; setAdapterId(nextAdapter); if (nextAdapter) setEngine('acestep'); }} disabled={engine === 'heartmula' || !adapterApiSupported || trainedAdapters.length === 0}><option value="">{t.baseAdapter}</option>{trainedAdapters.map((adapter) => <option key={adapter.id} value={adapter.id}>{adapter.name} · {adapter.model_variant} · {adapter.id.slice(0, 8)}</option>)}</select></label>
              <label className="field-wrap"><span>{t.language}</span><select className="field" value={language} onChange={(e) => setLanguage(e.target.value)}><option value="unknown">{t.autoDetectLanguage}</option><option value="ar">{t.languageArabic}</option><option value="en">{t.languageEnglish}</option><option value="zh">{t.languageChinese}</option><option value="ja">{t.languageJapanese}</option><option value="es">{t.languageSpanish}</option><option value="fr">{t.languageFrench}</option><option value="de">{t.languageGerman}</option><option value="it">{t.languageItalian}</option><option value="pt">{t.languagePortuguese}</option><option value="ko">{t.languageKorean}</option><option value="hi">{t.languageHindi}</option><option value="ru">{t.languageRussian}</option><option value="tr">{t.languageTurkish}</option></select></label>
            </div>
            {engine !== 'heartmula' && <p className={`mt-3 text-[11px] leading-5 ${adapterApiSupported ? 'text-slate-500' : 'text-amber-200/80'}`}>{adapterApiSupported ? (trainedAdapters.length ? t.adapterHint : t.adapterUnavailable) : (adapterCatalogNote || t.adapterApiUnsupported)}</p>}
            <div className="mt-6 flex flex-wrap items-center justify-between gap-4"><p className="max-w-xl text-[11px] leading-5 text-slate-500">{t.voiceNotice}</p><button className="primary-button" onClick={() => void doGenerate()} disabled={busy || (user !== null && q.remaining <= 0)}>{busy ? <LoaderCircle size={16} className="animate-spin"/> : <WandSparkles size={16}/ >}{busy ? t.generating : t.generate}</button></div>
          </section>
          <aside className="space-y-5">
            <div className="side-card"><div className="mb-4 flex items-center justify-between"><h3 className="text-sm font-semibold">{t.readiness}</h3><button className="icon-button" onClick={() => void refreshEngines()} title={t.refresh}><RefreshCw size={15}/></button></div>
              <EngineMini name="ACE-Step 1.5" status={engineList.acestep?.ready} t={t}/><EngineMini name="HeartMuLa 3B" status={engineList.heartmula?.ready} t={t}/><EngineMini name="BS-RoFormer separator" status={engineList.separator?.ready} t={t}/>
              <div className="mt-4 rounded-xl bg-white/[0.035] p-3 text-[11px] leading-5 text-slate-400">{t.engineDisclaimer}</div>
            </div>
            <div className="side-card"><div className="mb-3 flex items-center gap-2 text-sm font-semibold"><HardDrive size={16} className="text-blue-300"/>{t.training}</div><p className="text-xs leading-6 text-slate-400">{t.trainingNote}</p></div>
            <div className="side-card"><div className="mb-2 flex items-center gap-2 text-sm font-semibold"><Languages size={16} className="text-blue-300"/>{t.languageHeading}</div><p className="text-xs leading-6 text-slate-400">{t.languageAuto}</p></div>
          </aside>
        </div>}

        {tab === 'edit' && <section className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_330px]">
          <div className="studio-panel">
            <div className="mb-5 flex items-center gap-3"><div className="section-icon"><FileAudio size={19}/></div><div><h2 className="font-semibold">{t.editTitle}</h2><p className="mt-1 text-xs text-slate-500">{t.editEngineCaption}</p></div></div>
            <label className="upload-zone"><Upload size={23}/><span className="font-medium">{editFile?.name || t.sourceAudio}</span><span className="text-xs text-slate-500">{t.uploadPrompt}</span><input hidden type="file" accept="audio/*,.wav,.mp3,.flac,.m4a,.ogg" onChange={(e)=>setEditFile(e.target.files?.[0] || null)}/></label>
            <div className="mt-5 grid gap-4 sm:grid-cols-2">
              <label className="field-wrap"><span>{t.editMode}</span><select className="field" value={editMode} onChange={(e)=>setEditMode(e.target.value as typeof editMode)}><option value="cover">{t.cover}</option><option value="repaint">{t.repaint}</option><option value="complete" disabled={!engineList.acestep_complete_supported}>{t.complete} · {t.requiresXLBase}</option></select></label>
              <label className="field-wrap"><span>{t.voice}</span><select className="field" value={voice} onChange={(e)=>setVoice(e.target.value as typeof voice)}><option value="male">{t.male}</option><option value="female">{t.female}</option><option value="instrumental">{t.instrumental}</option></select></label>
              <label className="field-wrap sm:col-span-2"><span>{t.editInstruction}</span><textarea className="field min-h-[120px] resize-y" value={editPrompt} onChange={(e)=>setEditPrompt(e.target.value)} placeholder={t.editInstructionHint}/></label>
              <label className="field-wrap sm:col-span-2"><span>{t.editLyrics}</span><textarea className="field min-h-[110px] resize-y" value={editLyrics} onChange={(e)=>setEditLyrics(e.target.value)} placeholder={t.lyricsHint}/></label>
              {editMode === 'repaint' ? <><label className="field-wrap"><span>{t.repaintStart}</span><input className="field" type="number" min={0} step="0.5" value={repaintStart} onChange={(e)=>setRepaintStart(Math.max(0, Number(e.target.value)))}/></label><label className="field-wrap"><span>{t.repaintEnd}</span><input className="field" type="number" min={0.5} step="0.5" value={repaintEnd} onChange={(e)=>setRepaintEnd(Math.max(repaintStart + 0.5, Number(e.target.value)))}/></label></> : <label className="field-wrap sm:col-span-2"><span>{t.coverStrength} · {Math.round(coverStrength * 100)}%</span><input className="w-full accent-blue-300" type="range" min={0} max={1} step={0.05} value={coverStrength} onChange={(e)=>setCoverStrength(Number(e.target.value))}/></label>}
            </div>
            <div className="mt-6 flex flex-wrap items-center justify-between gap-4"><p className="max-w-xl text-[11px] leading-5 text-slate-500">{t.editPrerequisite}</p><button className="primary-button" disabled={!editFile || editBusy || !user || q.remaining <= 0 || editPrompt.trim().length < 8} onClick={()=>void startEdit()}>{editBusy?<LoaderCircle size={16} className="animate-spin"/>:<WandSparkles size={16}/ >}{editBusy?t.editWorking:t.editSubmit}</button></div>
          </div>
          <aside className="side-card h-fit"><h3 className="text-sm font-semibold">{t.officialTaskModes}</h3><div className="mt-4 space-y-3 text-xs leading-6 text-slate-400"><p><strong className="text-slate-200">Cover:</strong> {t.coverTaskDescription}</p><p><strong className="text-slate-200">Repaint:</strong> {t.repaintTaskDescription}</p><p><strong className="text-slate-200">Complete:</strong> {t.completeTaskDescription}</p></div><div className="mt-4 rounded-xl border border-amber-300/15 bg-amber-200/[0.04] p-3 text-[11px] leading-5 text-amber-100/80">{t.audioRightsNotice}</div></aside>
        </section>}

        {tab === 'library' && <section className="space-y-3">{!user ? <EmptyState text={t.signInFirst}/> : !dashboard?.songs?.length ? <EmptyState text={t.noSongs}/> : dashboard.songs.map((song)=><article key={song.id} className="song-row">
          <div className="song-cover"><Music2 size={21}/></div><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2"><h3 className="truncate text-sm font-semibold">{song.title}</h3><StatusPill status={song.status} t={t}/></div><p className="mt-1 truncate text-xs text-slate-500">{song.dialect} · {song.maqam} · {song.rhythm} · {formatDuration(song.durationSec || 240)} · {song.model}</p>{song.errorMessage && <p className="mt-1 text-xs text-rose-300">{song.errorMessage}</p>}</div>
          <div className="flex items-center gap-2">{song.audioUrl && <><button className="icon-button" onClick={() => { if(audioRef.current){audioRef.current.src=song.audioUrl!; void audioRef.current.play().catch((error) => setNotice({ type: 'error', text: error instanceof Error ? error.message : t.error }));}}} title={t.play}><Play size={16}/></button><a className="icon-button" href={song.audioUrl} download={song.audioDownloadName || `${song.title}.mp3`} title={t.download}><Download size={16}/></a></>}<button className="icon-button danger" onClick={()=>void deleteSong(song.id)} title={t.remove}><X size={16}/></button></div>
        </article>)}</section>}

        {tab === 'stems' && <section className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]"><div className="studio-panel"><div className="mb-5 flex items-center gap-3"><div className="section-icon"><Scissors size={19}/></div><div><h2 className="font-semibold">{t.stemTitle}</h2><p className="mt-1 text-xs text-slate-500">{t.separatorEngineCaption}</p></div></div><label className="upload-zone"><Upload size={23}/><span className="font-medium">{separationFile?.name || t.chooseFile}</span><span className="text-xs text-slate-500">{t.uploadPrompt}</span><input hidden type="file" accept="audio/*,.wav,.mp3,.flac,.m4a,.ogg" onChange={(e)=>setSeparationFile(e.target.files?.[0] || null)}/></label><div className="field-wrap mt-4 max-w-lg"><span>{t.separationProfile}</span><div className="field flex items-center">{t.separationProfileValue}</div></div><button onClick={()=>void startSeparation()} disabled={!separationFile || stemBusy} className="primary-button mt-5">{stemBusy ? <LoaderCircle size={16} className="animate-spin"/> : <Scissors size={16}/ >}{stemBusy?t.separating:t.separate}</button>{stemJob && <div className="mt-6 rounded-2xl border border-white/[0.07] bg-white/[0.025] p-4"><div className="flex items-center justify-between gap-3"><span className="text-sm font-semibold">{t.jobLabel} {stemJob.job_id.slice(0,8)}</span><div className="flex items-center gap-2"><StatusPill status={stemJob.status==='succeeded'?1:stemJob.status==='failed'?2:0} t={t}/>{!['queued','running'].includes(stemJob.status) && <button className="rounded-lg border border-rose-500/30 p-2 text-rose-300 transition hover:bg-rose-500/10" onClick={()=>void deleteStemJob().catch((error)=>setNotice({type:'error',text:error.message}))} title={t.remove} aria-label={t.remove}><X size={15}/></button>}</div></div>{stemJob.error && <p className="mt-3 text-xs text-rose-300">{stemJob.error}</p>}{stemJob.result?.stems?.map((item)=><div key={item.filename} className="mt-3 flex items-center justify-between gap-3 rounded-xl bg-black/20 p-3"><div className="min-w-0"><div className="truncate text-xs font-medium">{item.filename}</div><div className="text-[10px] text-slate-500">{formatDuration(item.duration_sec)} · {formatBytes(item.size_bytes)}</div></div><button className="icon-button" onClick={()=>void downloadStem(item.filename)}><Download size={16}/></button></div>)}</div>}</div><aside className="side-card h-fit"><h3 className="text-sm font-semibold">{t.separatorStatus}</h3><div className="mt-4"><EngineMini name="BS-RoFormer model" status={engineList.separator?.ready} t={t}/></div><p className="mt-4 text-xs leading-6 text-slate-400">{t.realCheckpointNote}</p></aside></section>}

        {tab === 'library-files' && <section className="studio-panel"><div className="mb-5 flex flex-wrap items-center justify-between gap-3"><div><h2 className="font-semibold">{t.privateAudioLibrary}</h2><p className="mt-1 text-xs text-slate-500">{t.privateAudioDescription}</p></div><div className="flex items-center gap-2"><label className="secondary-button cursor-pointer"><Upload size={15}/>{uploadFile?.name || t.chooseFile}<input hidden type="file" accept="audio/*,.wav,.mp3,.flac,.m4a,.ogg" onChange={(e)=>setUploadFile(e.target.files?.[0]||null)}/></label><button disabled={!uploadFile || audioBusy || !user} className="primary-button" onClick={()=>void uploadAudioFile()}>{audioBusy?<LoaderCircle size={15} className="animate-spin"/>:<Upload size={15}/ >}{t.upload}</button></div></div>{dashboard?.audioFiles?.length ? dashboard.audioFiles.map(file=><div className="file-row" key={file.id}><FileAudio size={18} className="text-blue-300"/><div className="min-w-0 flex-1"><div className="truncate text-sm font-medium">{file.title}</div><div className="text-[11px] text-slate-500">{file.originalFilename} · {formatBytes(file.sizeBytes)}</div></div><button className="icon-button" onClick={()=>void downloadAudioFile(file.id,file.originalFilename)} title={t.download}><Download size={16}/></button><button className="icon-button danger" onClick={()=>void deleteAudioFile(file.id)}><X size={16}/></button></div>) : <EmptyState text={t.noFiles}/>}</section>}

        {tab === 'training' && trainingAdmin && <TrainingPanel locale={locale} onAdaptersChanged={refreshTrainedAdapters}/>}

        {trainingAdmin && tab === 'engines' && <section className="grid gap-5 lg:grid-cols-2"><div className="studio-panel"><div className="mb-5 flex items-center justify-between"><h2 className="font-semibold">{t.readiness}</h2><button className="secondary-button" onClick={()=>void refreshEngines()}><RefreshCw size={14}/>{t.refresh}</button></div><div className="space-y-4"><EngineDetail name="ACE-Step 1.5" info={t.aceInfo} state={engineList.acestep} t={t}/><EngineDetail name="HeartMuLa OSS 3B" info={t.heartmulaInfo} state={engineList.heartmula} t={t}/><EngineDetail name="audio-separator / BS-RoFormer" info={t.separatorInfo} state={engineList.separator} t={t}/></div></div><div className="studio-panel"><h2 className="mb-4 font-semibold">{t.hostDiagnostics}</h2><div className="space-y-3 text-sm"><InfoLine label={t.cpu} value={`${engines?.hardware?.cuda_device_count ?? 0} CUDA GPU(s)`}/><InfoLine label={t.gpu} value={engines?.hardware?.cuda_available ? (engines.hardware.cuda_device_names || []).join(', ') : t.cudaUnavailable}/><InfoLine label={t.quotaTimezone} value="Asia/Riyadh"/><InfoLine label={t.dailyQuota} value={t.dailyQuotaValue}/><InfoLine label={t.modelWeights} value={t.notBundled}/></div><p className="mt-5 rounded-xl border border-amber-300/15 bg-amber-200/[0.04] p-3 text-xs leading-6 text-amber-100/80">{t.engineDisclaimer}</p></div></section>}
      </main>
      <footer className="border-t border-white/[0.06] px-5 py-6 text-center text-[10px] tracking-wide text-slate-600">NAGHM STUDIO · LOCAL MODEL INFERENCE · NO THIRD-PARTY MUSIC INFERENCE</footer>
      <audio onLoadStart={(e) => { e.currentTarget.hidden = false; }} hidden ref={audioRef} controls className="fixed bottom-4 left-4 z-40 w-[min(92vw,420px)] rounded-xl" />
    </div>
  );
}

function EngineMini({name,status,t}:{name:string;status?:boolean;t:(typeof STRINGS)[Locale]}) { return <div className="flex items-center justify-between border-b border-white/[0.055] py-3 last:border-0"><span className="text-xs text-slate-300">{name}</span><span className={`flex items-center gap-1.5 text-[10px] ${status?'text-emerald-300':'text-amber-300'}`}><span className={`h-1.5 w-1.5 rounded-full ${status?'bg-emerald-400':'bg-amber-400'}`}/>{status?t.ready:t.notReady}</span></div>; }
function EngineDetail({name,info,state,t}:{name:string;info:string;state?:any;t:(typeof STRINGS)[Locale]}) { return <div className="rounded-xl border border-white/[0.07] bg-white/[0.025] p-4"><div className="flex items-center justify-between gap-3"><div><div className="text-sm font-semibold">{name}</div><div className="mt-1 text-xs text-slate-500">{info}</div></div><span className={`rounded-lg px-2.5 py-1 text-[10px] ${state?.ready?'bg-emerald-400/10 text-emerald-300':'bg-amber-300/10 text-amber-200'}`}>{state?.ready?t.ready:t.notReady}</span></div><div className="mt-3 text-[11px] leading-5 text-slate-500">{state?.error || state?.diagnostic || state?.license || t.noCheckpoint}</div></div>; }
function EmptyState({text}:{text:string}) { return <div className="empty-state"><Headphones size={25}/><p>{text}</p></div>; }
function StatusPill({status,t}:{status:number|string;t:(typeof STRINGS)[Locale]}) { const label = status===1||status==='succeeded'?t.done:status===2||status==='failed'?t.failed:status==='queued'?t.queued:t.pending; return <span className={`status-pill ${status===1||status==='succeeded'?'status-ready':status===2||status==='failed'?'status-failed':'status-pending'}`}>{label}</span>; }
function InfoLine({label,value}:{label:string;value:string}) { return <div className="flex items-center justify-between gap-4 border-b border-white/[0.06] pb-3 last:border-0"><span className="text-xs text-slate-500">{label}</span><span className="text-xs font-medium text-slate-200">{value}</span></div>; }
