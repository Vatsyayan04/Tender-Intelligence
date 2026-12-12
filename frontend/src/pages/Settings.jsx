import { useEffect, useState } from 'react'
import { Save, CheckCircle2, XCircle, RefreshCw } from 'lucide-react'
import { api } from '../api'
import { useFetch, Spinner, ErrorBox, PageHeader, Badge } from '../components/ui'

const LABELS = { capability: 'Product & technical capability', eligibility: 'Mandatory eligibility & certifications', experience: 'Relevant prior experience', financial: 'Financial & contract capacity', geographic: 'Geographic & delivery feasibility', strategic: 'Strategic relevance' }

export default function Settings() {
  const { data, error, loading, setData } = useFetch(() => api.get('/settings'), [])
  const [w, setW] = useState(null)
  const [sch, setSch] = useState(null)
  const [kw, setKw] = useState('')
  const [pages, setPages] = useState(2)
  const [msg, setMsg] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!data) return
    setW(data.match_weights); setSch(data.schedule)
    setKw((data.search_keywords?.keywords || []).join(', ')); setPages(data.search_keywords?.pages_per_keyword || 2)
  }, [data])
  if (loading && !data) return <Spinner />
  if (error) return <ErrorBox error={error} />
  if (!w || !sch) return null
  const total = Object.values(w).reduce((a, b) => a + Number(b || 0), 0)
  const save = async (rescore) => {
    setBusy(true); setErr(null); setMsg(null)
    try {
      const r = await api.put('/settings', { match_weights: w, schedule: sch, search_keywords: { keywords: kw.split(',').map((x) => x.trim()).filter(Boolean), pages_per_keyword: pages } })
      setData(r)
      if (rescore) { const x = await api.post('/matches/rescore'); setMsg(`Saved. Re-scored ${x.evaluated} tender–client pairs with the new weights.`) } else setMsg('Settings saved.')
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  const llm = data.llm
  return (
    <>
      <PageHeader title="Settings" subtitle="Scoring weights, discovery scope, schedule and AI provider." />
      <ErrorBox error={err} />
      {msg && <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-[13px] text-emerald-900 mb-4">{msg}</div>}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <div className="card">
          <div className="card-h"><span className="card-t">Matching weights</span><Badge tone={Math.round(total) === 100 ? 'green' : 'amber'}>Total {total}% {Math.round(total) !== 100 && '(normalised to 100)'}</Badge></div>
          <div className="p-5 space-y-4">
            {Object.keys(LABELS).map((k) => (
              <div key={k}>
                <div className="flex justify-between text-[13px] mb-1"><span>{LABELS[k]}</span><span className="tabular-nums font-semibold">{w[k]}%</span></div>
                <input type="range" min={0} max={60} value={w[k]} onChange={(e) => setW((s) => ({ ...s, [k]: Number(e.target.value) }))} className="w-full accent-blue-600" />
              </div>
            ))}
            <p className="text-[12px] text-slate-500">Mandatory eligibility is also evaluated separately: a confirmed failure blocks qualification regardless of weights. Qualification threshold: fit ≥ {data.qualify_threshold}.</p>
            <div className="flex gap-2"><button className="btn-primary" disabled={busy} onClick={() => save(true)}><RefreshCw size={14} className={busy ? 'animate-spin' : ''} />Save & re-score all matches</button></div>
          </div>
        </div>
        <div className="space-y-4">
          <div className="card">
            <div className="card-h"><span className="card-t">AI provider</span></div>
            <div className="p-5 text-[13px] space-y-2">
              <div className="flex items-center gap-2">{llm.ping.ok ? <CheckCircle2 size={15} className="text-emerald-600" /> : <XCircle size={15} className="text-red-600" />}<span className="font-medium">{llm.provider}</span><span className="font-mono text-[12px] text-slate-600">{llm.model}</span><span className="text-slate-500">— {llm.ping.detail}</span></div>
              <div className="text-slate-600">Status: {llm.circuit_open ? <Badge tone="amber">paused{llm.last_error?.includes('daily quota') ? ' (daily quota used)' : ' (repeated failures)'}</Badge> : <Badge tone="green">available</Badge>} · per-run budget {llm.budget_per_run} calls</div>
              {llm.fallback && <div className="text-slate-600">Fallback: <span className="font-medium">{llm.fallback.provider}</span> <span className="font-mono text-[12px]">{llm.fallback.model}</span> {llm.fallback.available ? <Badge tone={llm.circuit_open ? 'blue' : 'slate'}>{llm.circuit_open ? 'answering now' : 'standing by'}</Badge> : <Badge tone="red">unavailable</Badge>}{llm.fallback.calls ? <span className="text-slate-500"> · {llm.fallback.calls} answers since restart</span> : null}</div>}
              <p className="text-[12px] text-slate-500">Configure with <span className="font-mono">LLM_PROVIDER</span> (ollama | openai | gemini | anthropic | none), <span className="font-mono">LLM_MODEL</span>, an optional <span className="font-mono">LLM_FALLBACK_PROVIDER</span> and the provider key in the server's <span className="font-mono">.env</span>. Keys are never sent to the browser. {llm.fallback ? 'While the primary is paused the fallback answers; its results are labelled with its model and redone by the primary later. If neither is available, steps use deterministic rules, labelled accordingly.' : 'When the LLM is unavailable every step falls back to deterministic rules and is labelled accordingly.'}</p>
            </div>
          </div>
          <div className="card">
            <div className="card-h"><span className="card-t">Morning digest schedule (IST)</span></div>
            <div className="p-5 flex flex-wrap items-center gap-3 text-[13px]">
              <input type="time" className="input w-32" value={`${String(sch.digest_hour).padStart(2, '0')}:${String(sch.digest_minute).padStart(2, '0')}`} onChange={(e) => { const [h, m] = e.target.value.split(':'); setSch((s) => ({ ...s, digest_hour: +h, digest_minute: +m })) }} />
              <label className="flex items-center gap-2"><input type="checkbox" checked={!!sch.auto_run_agent} onChange={(e) => setSch((s) => ({ ...s, auto_run_agent: e.target.checked }))} />Run the full agent before the digest</label>
              <span className="text-slate-500 text-[12px]">Next run: {data.scheduler.next_run ? new Date(data.scheduler.next_run).toLocaleString('en-IN') : '—'}</span>
            </div>
          </div>
          <div className="card">
            <div className="card-h"><span className="card-t">GeM discovery scope</span></div>
            <div className="p-5 space-y-3">
              <label className="block"><span className="label">Search keywords (comma-separated)</span><textarea className="input mt-1" rows={4} value={kw} onChange={(e) => setKw(e.target.value)} /></label>
              <label className="flex items-center gap-2 text-[13px]">Pages per keyword (10 bids/page)<input type="number" min={1} max={10} className="input w-20" value={pages} onChange={(e) => setPages(+e.target.value)} /></label>
              <button className="btn-secondary" disabled={busy} onClick={() => save(false)}><Save size={14} />Save schedule & scope</button>
            </div>
          </div>
        </div>
      </div>
    </>
  )
}
