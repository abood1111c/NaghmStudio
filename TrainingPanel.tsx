import { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, Cpu, Database, FileArchive, LoaderCircle, Play, RefreshCw, Square, Upload, Zap } from 'lucide-react';
import { authFetch } from '../lib/firebase';

type TrainingDataset = {
  id: string; name: string; track_count: number; total_duration_sec: number;
  tensor_ready: boolean; tensor_variant?: string | null; created_at: string;
};
type TrainingSystem = {
  training_cli_ready: boolean; ace_step_repo_ready: boolean; ace_step_python_ready: boolean;
  checkpoints_root_ready: boolean; available_model_variants: string[];
  shared_preprocessing_assets?: { vae_ready: boolean; text_encoder_ready: boolean; tokenizer_ready: boolean; all_ready: boolean };
  hardware?: { python_ready?: boolean; cuda_available?: boolean; devices?: Array<{name:string;vram_bytes:number}>; max_device_vram_gb?: number; error?: string };
  minimum_vram_gb: number; recommended_vram_gb: number; training_busy: boolean;
  supported_adapters: string[]; training_engine: string;
  not_trainable_here?: Record<string,string>;
};
type TrainingRun = {
  id: string; dataset_id: string; phase: 'preprocess'|'train'; status: string;
  config: Record<string, any>; error?: string | null; exit_code?: number | null;
  created_at: string; updated_at: string; log_tail: string;
};

const seconds = (value: number) => {
  const total = Math.max(0, Math.round(value || 0));
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), s = total % 60;
  return h ? `${h}h ${m}m` : `${m}m ${s}s`;
};

export default function TrainingPanel({ locale, onAdaptersChanged }: { locale: 'en'|'ar'; onAdaptersChanged: () => Promise<void> }) {
  const ar = locale === 'ar';
  const [allowed, setAllowed] = useState<boolean|null>(null);
  const [system, setSystem] = useState<TrainingSystem|null>(null);
  const [datasets, setDatasets] = useState<TrainingDataset[]>([]);
  const [runs, setRuns] = useState<TrainingRun[]>([]);
  const [selectedDataset, setSelectedDataset] = useState('');
  const [archive, setArchive] = useState<File|null>(null);
  const [datasetName, setDatasetName] = useState('Khaleeji and Arabic music corpus');
  const [variant, setVariant] = useState('xl_sft');
  const [maxDuration, setMaxDuration] = useState(240);
  const [epochs, setEpochs] = useState(100);
  const [rank, setRank] = useState(32);
  const [alpha, setAlpha] = useState(64);
  const [learningRate, setLearningRate] = useState('0.0001');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{kind:'success'|'error'|'info';message:string}|null>(null);
  const [selectedRun, setSelectedRun] = useState('');

  const refresh = useCallback(async () => {
    const accessResponse = await authFetch('/api/training/access');
    if (!accessResponse.ok) throw new Error('Training access could not be verified.');
    const access = await accessResponse.json();
    setAllowed(Boolean(access.allowed));
    if (!access.allowed) return;
    const [systemResponse, datasetsResponse, runsResponse] = await Promise.all([
      authFetch('/api/training/system'), authFetch('/api/training/datasets'), authFetch('/api/training/runs'),
    ]);
    const [systemBody, datasetBody, runBody] = await Promise.all([
      systemResponse.json(), datasetsResponse.json(), runsResponse.json(),
    ]);
    if (!systemResponse.ok) throw new Error(systemBody.error || 'Training diagnostics unavailable.');
    if (!datasetsResponse.ok) throw new Error(datasetBody.error || 'Training datasets unavailable.');
    if (!runsResponse.ok) throw new Error(runBody.error || 'Training runs unavailable.');
    setSystem(systemBody);
    setDatasets(datasetBody.datasets || []);
    setRuns(runBody.runs || []);
    if (!selectedDataset && datasetBody.datasets?.length) setSelectedDataset(datasetBody.datasets[0].id);
    if (systemBody.available_model_variants?.length && !systemBody.available_model_variants.includes(variant)) setVariant(systemBody.available_model_variants[0]);
  }, [selectedDataset, variant]);

  useEffect(() => { void refresh().catch((error) => setNotice({kind:'error',message:error.message})); }, [refresh]);
  const currentRun = useMemo(() => runs.find((run) => run.id === selectedRun) || runs[0] || null, [runs, selectedRun]);
  useEffect(() => {
    if (currentRun?.phase === 'train' && currentRun.status === 'succeeded') {
      void onAdaptersChanged().catch((error) => setNotice({kind:'error',message:error instanceof Error ? error.message : 'Trained adapter catalog refresh failed.'}));
    }
  }, [currentRun?.id, currentRun?.phase, currentRun?.status, onAdaptersChanged]);

  useEffect(() => {
    if (!currentRun || !['queued','running','stopping'].includes(currentRun.status)) return;
    const timer = window.setInterval(() => {
      void authFetch(`/api/training/runs/${currentRun.id}`).then(async (response) => {
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(body.error || 'Could not refresh training run.');
        const latest = body.run as TrainingRun;
        setRuns((old) => [latest, ...old.filter((run) => run.id !== latest.id)]);
      }).catch((error) => setNotice({kind:'error',message:error.message}));
    }, 3000);
    return () => window.clearInterval(timer);
  }, [currentRun?.id, currentRun?.status]);

  const uploadDataset = async () => {
    if (!archive) return;
    setBusy(true); setNotice(null);
    try {
      const form = new FormData(); form.append('archive', archive); form.append('name', datasetName);
      const response = await authFetch('/api/training/datasets', {method:'POST', body:form});
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || body.error || 'Dataset import failed.');
      setArchive(null); setNotice({kind:'success',message:body.message || `Validated ${body.dataset?.track_count || 0} tracks.`});
      await refresh();
      if (body.dataset?.id) setSelectedDataset(body.dataset.id);
    } catch (error) { setNotice({kind:'error',message:error instanceof Error ? error.message : 'Dataset import failed.'}); }
    finally { setBusy(false); }
  };

  const startPreprocess = async () => {
    if (!selectedDataset) return;
    setBusy(true); setNotice(null);
    try {
      const response = await authFetch('/api/training/preprocess', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({dataset_id:selectedDataset,model_variant:variant,max_duration:maxDuration})});
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || body.error || 'Preprocessing could not start.');
      setSelectedRun(body.run_id); setNotice({kind:'info',message:body.message || 'Official ACE-Step preprocessing queued.'});
      await refresh();
    } catch (error) { setNotice({kind:'error',message:error instanceof Error ? error.message : 'Preprocessing failed.'}); }
    finally { setBusy(false); }
  };

  const startTraining = async () => {
    if (!selectedDataset) return;
    setBusy(true); setNotice(null);
    try {
      const response = await authFetch('/api/training/start', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
        dataset_id:selectedDataset,model_variant:variant,adapter_type:'lora',epochs,rank,alpha,
        learning_rate:Number(learningRate),batch_size:1,gradient_accumulation:4,save_every:10,
        offload_encoder:true,gradient_checkpointing:true,
      })});
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || body.error || 'Training could not start.');
      setSelectedRun(body.run_id); setNotice({kind:'info',message:body.message || 'Training queued.'});
      await refresh();
    } catch (error) { setNotice({kind:'error',message:error instanceof Error ? error.message : 'Training failed.'}); }
    finally { setBusy(false); }
  };

  const stopRun = async () => {
    if (!currentRun) return;
    setBusy(true);
    try {
      const response = await authFetch(`/api/training/runs/${currentRun.id}/stop`,{method:'POST'});
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || body.error || 'Stop request failed.');
      await refresh();
    } catch (error) { setNotice({kind:'error',message:error instanceof Error ? error.message : 'Stop failed.'}); }
    finally { setBusy(false); }
  };

  if (allowed === false) return <section className="studio-panel"><div className="flex items-center gap-3"><AlertTriangle className="text-amber-300"/><div><h2 className="font-semibold">{ar?'التدريب مقيد للمشغّل':'Operator-only training'}</h2><p className="mt-1 text-sm text-slate-400">{ar?'هذه الصفحة متاحة فقط لحساب مشغّل موثّق مضاف في NAGHM_TRAINING_ADMIN_EMAILS.':'This page is restricted to a verified operator email listed in NAGHM_TRAINING_ADMIN_EMAILS.'}</p></div></div></section>;

  if (allowed === null) return <section className="studio-panel flex items-center gap-3 text-sm text-slate-400"><LoaderCircle className="animate-spin" size={18}/>{ar?'التحقق من صلاحية التدريب…':'Verifying training access…'}</section>;

  const active = Boolean(system?.training_busy || currentRun && ['queued','running','stopping'].includes(currentRun.status));
  const selected = datasets.find((dataset) => dataset.id === selectedDataset);
  const gpuReady = Boolean(system?.hardware?.cuda_available && (system.hardware.max_device_vram_gb || 0) >= (system.minimum_vram_gb || 16));
  const preprocessingReady = Boolean(gpuReady && system?.training_cli_ready && system?.shared_preprocessing_assets?.all_ready);

  return <section className="space-y-5">
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
      <div className="studio-panel">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div><div className="flex items-center gap-2"><Database size={18} className="text-blue-300"/><h2 className="font-semibold">{ar?'بيانات التدريب':'Training corpus'}</h2></div><p className="mt-1 text-xs text-slate-500">{ar?'ارفع أرشيف ZIP يحتوي manifest.csv والتسجيلات المرخّصة.':'Import a ZIP containing manifest.csv and rights-cleared audio recordings.'}</p></div>
          <button className="secondary-button" onClick={()=>void refresh()}><RefreshCw size={14}/>{ar?'تحديث':'Refresh'}</button>
        </div>
        <label className="field-wrap"><span>{ar?'اسم مجموعة البيانات':'Dataset name'}</span><input className="field" value={datasetName} onChange={(e)=>setDatasetName(e.target.value)} maxLength={80}/></label>
        <label className="upload-zone mt-4"><FileArchive size={24}/><span className="font-medium">{archive?.name || (ar?'اختر أرشيف بيانات التدريب':'Choose training ZIP archive')}</span><span className="text-xs text-slate-500">{ar?'يتضمن manifest.csv وملفات الصوت المرتبطة':'Must contain manifest.csv and its referenced audio files'}</span><input hidden type="file" accept=".zip,application/zip" onChange={(e)=>setArchive(e.target.files?.[0] || null)}/></label>
        <button className="primary-button mt-4" disabled={!archive || busy || active} onClick={()=>void uploadDataset()}><Upload size={15}/>{busy?(ar?'جارٍ الاستيراد…':'Importing…'):(ar?'فحص واستيراد المجموعة':'Validate & import dataset')}</button>
        <div className="mt-6 space-y-2">
          <div className="text-xs font-semibold text-slate-400">{ar?'مجموعات البيانات المقبولة':'Validated datasets'}</div>
          {datasets.length ? datasets.map((dataset)=><button key={dataset.id} onClick={()=>setSelectedDataset(dataset.id)} className={`w-full rounded-xl border p-3 text-start transition ${selectedDataset===dataset.id?'border-blue-400/40 bg-blue-400/[0.07]':'border-white/[0.07] bg-white/[0.02] hover:bg-white/[0.04]'}`}><div className="flex items-center justify-between gap-3"><span className="truncate text-sm font-medium">{dataset.name}</span><span className="text-[10px] text-emerald-300">{dataset.tensor_ready?(ar?'تم تجهيز Tensors':'Tensors ready'):(ar?'تم التحقق':'Validated')}</span></div><div className="mt-1 text-[11px] text-slate-500">{dataset.track_count} {ar?'تسجيل':'tracks'} · {seconds(dataset.total_duration_sec)}{dataset.tensor_variant?` · ${dataset.tensor_variant}`:''}</div></button>) : <p className="rounded-xl border border-dashed border-white/10 p-4 text-xs text-slate-500">{ar?'لم يتم استيراد مجموعة بيانات بعد.':'No training dataset has been imported yet.'}</p>}
        </div>
      </div>

      <aside className="side-card h-fit">
        <h3 className="flex items-center gap-2 text-sm font-semibold"><Cpu size={17}/>{ar?'جاهزية التدريب على الخادم':'Training host readiness'}</h3>
        <div className="mt-4 space-y-3">
          <ReadinessRow ar={ar} label={ar?"أداة تدريب ACE-Step V2":"ACE-Step Training V2 CLI"} ready={Boolean(system?.training_cli_ready)}/>
          <ReadinessRow ar={ar} label={ar?"بيئة Python الخاصة بـ ACE-Step":"ACE-Step Python environment"} ready={Boolean(system?.ace_step_python_ready)}/>
          <ReadinessRow ar={ar} label={ar?"CUDA في بيئة ACE-Step":"CUDA in ACE-Step environment"} ready={Boolean(system?.hardware?.cuda_available)}/>
          <ReadinessRow ar={ar} label={ar?"الحد الأدنى لذاكرة GPU":"Minimum VRAM"} ready={gpuReady} detail={`${(system?.hardware?.max_device_vram_gb || 0).toFixed(1)} / ${system?.minimum_vram_gb || 16} GB`}/>
          <ReadinessRow ar={ar} label={ar?"أوزان نموذج ACE-Step":"ACE-Step checkpoint"} ready={Boolean(system?.available_model_variants?.length)}/>
          <ReadinessRow ar={ar} label={ar?"مرمّز VAE الصوتي المشترك":"Shared audio VAE"} ready={Boolean(system?.shared_preprocessing_assets?.vae_ready)}/>
          <ReadinessRow ar={ar} label={ar?"مرمّز النص Qwen3":"Qwen3 text encoder"} ready={Boolean(system?.shared_preprocessing_assets?.text_encoder_ready)}/>
          <ReadinessRow ar={ar} label={ar?"مجزّئ النص Qwen":"Qwen tokenizer"} ready={Boolean(system?.shared_preprocessing_assets?.tokenizer_ready)}/>
        </div>
        {system?.hardware?.devices?.map((device)=><div key={device.name} className="mt-3 rounded-lg bg-black/20 p-3 text-[11px] text-slate-400">{device.name}<span className="float-end font-mono">{(device.vram_bytes/1024**3).toFixed(1)} GB</span></div>)}
        {system?.hardware?.error && <p className="mt-3 text-xs leading-5 text-amber-200">{system.hardware.error}</p>}
        <p className="mt-4 text-[11px] leading-5 text-slate-500">{ar?'لن تتاح معالجة البيانات قبل التحقق من CUDA وذاكرة GPU الكافية وملفات VAE وQwen3 وTokenizer الأصلية. الحد الأدنى التشغيلي 16 GB VRAM والموصى به 20 GB أو أكثر.':'Preprocessing stays disabled until CUDA, sufficient VRAM, the real VAE, Qwen3 encoder and tokenizer are all verified. Operational minimum: 16 GB VRAM; 20 GB or more recommended.'}</p>
      </aside>
    </div>

    <div className="studio-panel">
      <div className="mb-5 flex items-center gap-2"><Zap size={18} className="text-amber-300"/><h2 className="font-semibold">{ar?'مراحل التدريب الفعلية':'Real training workflow'}</h2></div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-white/[0.07] p-4">
          <div className="mb-3 flex items-center justify-between"><h3 className="text-sm font-semibold">01 · {ar?'معالجة بيانات الصوت':'Tensor preprocessing'}</h3><span className="text-[10px] text-blue-200">{ar?'واجهة ACE-Step الرسمية':'Official ACE-Step CLI'}</span></div>
          <label className="field-wrap"><span>{ar?'النموذج الأساسي':'Base model variant'}</span><select className="field" value={variant} onChange={(e)=>setVariant(e.target.value)} disabled={active}><option value="xl_sft">XL-SFT · 4B</option><option value="xl_base" disabled={!system?.available_model_variants?.includes('xl_base')}>XL-Base · 4B</option><option value="xl_turbo" disabled={!system?.available_model_variants?.includes('xl_turbo')}>XL-Turbo · 4B</option><option value="sft" disabled={!system?.available_model_variants?.includes('sft')}>SFT · 2B</option><option value="base" disabled={!system?.available_model_variants?.includes('base')}>Base · 2B</option><option value="turbo" disabled={!system?.available_model_variants?.includes('turbo')}>Turbo · 2B</option></select></label>
          <label className="field-wrap mt-3"><span>{ar?'أقصى مدة لكل تسجيل':'Maximum seconds per track'} · {maxDuration}s</span><input className="field" type="range" min={30} max={600} step={30} value={maxDuration} onChange={(e)=>setMaxDuration(Number(e.target.value))}/></label>
          <button className="primary-button mt-4 w-full" disabled={!selected?.id || !system?.available_model_variants?.includes(variant) || !preprocessingReady || active || busy} onClick={()=>void startPreprocess()}><Activity size={15}/>{ar?'بدء تجهيز Tensors':'Start official tensor preprocessing'}</button>
          <p className="mt-3 text-[11px] leading-5 text-slate-500">{ar?'تقوم هذه المرحلة باستدعاء معالج ACE-Step الرسمي ثنائي المرور، ولا تُعد تدريباً حتى الآن.':'This invokes the upstream two-pass ACE-Step preprocessor. This stage creates tensors; it does not train weights yet.'}</p>
        </div>
        <div className="rounded-xl border border-white/[0.07] p-4">
          <div className="mb-3 flex items-center justify-between"><h3 className="text-sm font-semibold">02 · {ar?'تدريب محول الموسيقى':'Train music adapter'}</h3><span className="text-[10px] text-blue-200">{ar?'منظومة التدريب الرسمية V2':'Official Training V2'}</span></div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="field-wrap"><span>{ar?'نوع المحول':'Adapter type'}</span><div className="field flex items-center">{ar?"LoRA · PEFT (يظهر في قائمة أساليب التوليد بعد التحقق من الأوزان)":"LoRA · PEFT (listed in the generation style selector after artifact verification)"}</div></div>
            <label className="field-wrap"><span>{ar?'عدد العصور':'Epochs'}</span><input className="field" type="number" min={1} max={2000} value={epochs} onChange={(e)=>setEpochs(Number(e.target.value))}/></label>
            <label className="field-wrap"><span>{ar?'رتبة المحول / البعد الخطي':'Rank / Linear dim'}</span><input className="field" type="number" min={1} max={256} value={rank} onChange={(e)=>setRank(Number(e.target.value))}/></label>
            <label className="field-wrap"><span>{ar?'قيمة Alpha':'Alpha'}</span><input className="field" type="number" min={1} max={512} value={alpha} onChange={(e)=>setAlpha(Number(e.target.value))}/></label>
            <label className="field-wrap sm:col-span-2"><span>{ar?'معدل التعلم':'Learning rate'}</span><input className="field" value={learningRate} onChange={(e)=>setLearningRate(e.target.value)} inputMode="decimal"/></label>
          </div>
          <button className="primary-button mt-4 w-full" disabled={!selected?.tensor_ready || selected.tensor_variant!==variant || !gpuReady || active || busy} onClick={()=>void startTraining()}><Play size={15}/>{ar?'بدء التدريب الحقيقي':'Start actual model training'}</button>
          <p className="mt-3 text-[11px] leading-5 text-slate-500">{ar?'لن يتفعّل الزر إلا بعد إنتاج tensors للنموذج الأساسي المحدد. يتم حفظ أوزان المحول فقط ولا يتم استبدال checkpoint الأصلي.':'Enabled only after model-matched tensors exist. The run writes adapter weights and never overwrites the original base checkpoint.'}</p>
        </div>
      </div>
      {notice && <div className={`mt-4 rounded-xl border p-3 text-xs leading-5 ${notice.kind==='error'?'border-rose-400/20 bg-rose-400/[0.06] text-rose-200':notice.kind==='success'?'border-emerald-400/20 bg-emerald-400/[0.06] text-emerald-200':'border-blue-400/20 bg-blue-400/[0.06] text-blue-100'}`}>{notice.message}</div>}
    </div>

    <div className="studio-panel">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3"><h2 className="font-semibold">{ar?'مراقبة التدريب وسجل التشغيل':'Training runs & logs'}</h2>{currentRun && ['queued','running','stopping'].includes(currentRun.status) && <button className="secondary-button text-rose-200" onClick={()=>void stopRun()} disabled={busy}><Square size={13}/>{ar?'إيقاف التدريب':'Stop training'}</button>}</div>
      {currentRun ? <>
        <div className="flex flex-wrap items-center gap-3"><span className="text-xs font-semibold">{currentRun.phase==='preprocess'?(ar?'تجهيز Tensors':'Preprocessing'):(ar?'تدريب المحول':'Adapter training')}</span><span className={`status-pill ${currentRun.status==='succeeded'?'status-ready':currentRun.status==='failed'?'status-failed':'status-pending'}`}>{runStatusLabel(currentRun.status, ar)}</span><span className="text-[10px] text-slate-500">{new Date(currentRun.created_at).toLocaleString(ar ? 'ar-SA-u-ca-gregory-nu-latn' : 'en-US')}</span></div>
        {currentRun.error && <p className="mt-3 text-xs text-rose-200">{currentRun.error}</p>}
        {currentRun.phase==='train' && currentRun.status==='succeeded' && <div className="mt-3 flex items-center gap-2 text-xs text-emerald-200"><CheckCircle2 size={15}/>{ar?'تم التحقق من ملفات LoRA وحفظها في مكتبة المحوّلات. وتم ربطها بقائمة أساليب التوليد لاستخدامها مع محرك ACE-Step المحلي.':'LoRA adapter files were verified and published to the adapter catalog. The adapter catalog has been refreshed and this adapter is available in the generation style selector when ACE-Step reports its LoRA API as ready.'}</div>}
        <pre className="mt-4 max-h-80 overflow-auto rounded-xl bg-black/40 p-4 text-[10px] leading-5 text-slate-300" dir="ltr">{currentRun.log_tail || (ar?'بانتظار مخرجات ACE-Step…':'Waiting for ACE-Step output…')}</pre>
      </> : <p className="text-xs text-slate-500">{ar?'لا توجد عمليات تدريب بعد.':'No training runs yet.'}</p>}
    </div>

    <div className="side-card">
      <div className="flex items-center gap-2"><AlertTriangle size={17} className="text-amber-300"/><h3 className="text-sm font-semibold">{ar?'نطاق المحركات بدقة':'Engine training scope'}</h3></div>
      <div className="mt-3 grid gap-3 md:grid-cols-3">
        <ScopeCard title="ACE-Step 1.5" body={ar?'قابل للتدريب فعلياً عبر مدرب LoRA الرسمي في ACE-Step Training V2.':'Actually trainable here through the official ACE-Step Training V2 LoRA trainer.'}/>
        <ScopeCard title="HeartMuLa 3B" body={ar?'للتوليد والاستدلال فقط. لا نعلن تدريبه لعدم توفر مسار ضبط دقيق رسمي مدعوم في حزمة التشغيل الحالية.':'Inference only. No supported public fine-tuning workflow is bundled in this deployment.'}/>
        <ScopeCard title="BS-RoFormer" body={ar?'لفصل المسارات الصوتية فقط. لا يتعلم المقامات أو اللهجات ولا يتم تدريبه في هذا المشروع.':'Source separation only. It does not learn dialects or maqamat and is not trained here.'}/>
      </div>
    </div>
  </section>;
}

function ReadinessRow({label,ready,detail,ar}:{label:string;ready:boolean;detail?:string;ar:boolean}) {
  const status = ready ? (ar ? 'جاهز' : 'Ready') : (ar ? 'غير جاهز' : 'Not ready');
  return <div className="flex items-center justify-between gap-3 border-b border-white/[0.06] pb-2 last:border-0"><span className="text-[11px] text-slate-400">{label}</span><span className={`text-[10px] ${ready?'text-emerald-300':'text-amber-300'}`}>{detail || status}</span></div>;
}

function runStatusLabel(status:string, ar:boolean) {
  if (!ar) return status;
  const labels:Record<string,string> = { queued:'في قائمة الانتظار', running:'قيد التنفيذ', stopping:'جارٍ الإيقاف', succeeded:'مكتمل', failed:'فشل', cancelled:'أُلغي', canceled:'أُلغي' };
  return labels[status] || status;
}
function ScopeCard({title,body}:{title:string;body:string}) {
  return <div className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-3"><div className="text-xs font-semibold text-slate-200">{title}</div><p className="mt-2 text-[11px] leading-5 text-slate-500">{body}</p></div>;
}
