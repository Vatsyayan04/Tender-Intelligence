import { useEffect, useRef, useState } from 'react'
import { CheckCircle2, Circle, Loader2, XCircle, Play, Radar, Filter, FileText, Users, FileSignature, Send, CalendarClock } from 'lucide-react'
import { api } from '../api'
import { useAgent } from '../App'
import { useFetch, Spinner, ErrorBox, PageHeader, Badge, fmtDate, Empty } from '../components/ui'

const STEP_ICON = { discover: Radar, filter: Filter, documents: FileText, match: Users, brief: FileSignature, outreach: Send, track: CalendarClock }
const ORDER = ['discover', 'filter', 'documents', 'match', 'brief', 'outreach', 'track']
const LV = { error: 'text-red-700 bg-red-50', warn: 'text-amber-800 bg-amber-50', decision: 'text-blue-800 bg-blue-50', info: 'text-slate-600 bg-slate-100' }

function dur(a, b) {
  if (!a) return ''
  const s = Math.max(0, ((b ? new Date(b) : new Date()) - new Date(a)) / 1000)
  return s < 60 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`
}

function RunView({ runId }) {
  const [run, setRun] = useState(null)
  const [events, setEvents] = useState([])
  const last = useRef(0)
  const [levels, setLevels] = useState({ info: true, decision: true, warn: true, error: true })
  useEffect(() => {
    let stop = false
    last.current = 0
    setEvents([])
    const load = async () => {
      try {
        const r = await api.get(`/agent/runs/${runId}?after_event=${last.current}`)
        if (stop) return
        setRun(r)
        if (r.events.length) { last.current = r.events[r.events.length - 1].id; setEvents((e) => [...e, ...r.events]) }
        if (r.status === 'running') setTimeout(load, 2000)
      } catch { if (!stop) setTimeout(load, 4000) }
    }
    load()
    return () => { stop = true }
  }, [runId])
  if (!run) return <Spinner />
  const steps = run.steps || {}
  return (
    <div className="space-y-4">
      <div className="card p-5">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-2"><span className="card-t text-[15px]">Run #{run.id}</span><Badge tone={run.status === 'running' ? 'blue' : run.status === 'completed' ? 'green' : run.status === 'failed' ? 'red' : 'amber'} className="capitalize">{run.status.replaceAll('_', ' ')}</Badge><span className="text-[12px] text-slate-500">{run.trigger} · started {fmtDate(run.started_at)} · {dur(run.started_at, run.finished_at)}</span></div>
          {run.stats?.llm && <span className="text-[11.5px] text-slate-500">LLM {run.stats.llm.provider}/{run.stats.llm.model} · {run.stats.llm.calls_this_run} calls</span>}
        </div>
        <ol className="grid grid-cols-1 md:grid-cols-7 gap-2">
          {ORDER.map((k) => {
            const s = steps[k] || { status: 'pending' }
            const I = STEP_ICON[k]
            const state = s.status
            return (
              <li key={k} className={`rounded-lg border p-3 ${state === 'running' ? 'border-blue-300 bg-blue-50/50' : state === 'failed' ? 'border-red-200 bg-red-50/40' : state === 'completed' ? 'border-slate-200 bg-white' : 'border-dashed border-slate-200 bg-slate-50/50'}`}>
                <div className="flex items-center justify-between">
                  <I size={15} className={state === 'pending' ? 'text-slate-300' : 'text-slate-600'} />
                  {state === 'running' ? <Loader2 size={14} className="animate-spin text-blue-600" /> : state === 'completed' ? <CheckCircle2 size={14} className="text-emerald-600" /> : state === 'failed' ? <XCircle size={14} className="text-red-600" /> : <Circle size={14} className="text-slate-300" />}
                </div>
                <div className={`text-[12px] font-medium mt-2 leading-tight ${state === 'pending' ? 'text-slate-400' : 'text-slate-800'}`}>{s.label || k}</div>
                <div className="text-[11px] text-slate-500 mt-1 tabular-nums">{s.started_at ? dur(s.started_at + 'Z', s.finished_at ? s.finished_at + 'Z' : null) : ''}</div>
                {s.counts && <div className="text-[10.5px] text-slate-500 mt-1 leading-snug">{Object.entries(s.counts).slice(0, 3).map(([a, b]) => `${a.replaceAll('_', ' ')}: ${b}`).join(' · ')}</div>}
              </li>
            )
          })}
        </ol>
      </div>
      <div className="card">
        <div className="card-h"><span className="card-t">Execution log & decisions</span>
          <div className="flex gap-1">{Object.keys(levels).map((l) => <button key={l} onClick={() => setLevels((s) => ({ ...s, [l]: !s[l] }))} className={`rounded px-2 py-0.5 text-[11px] font-medium capitalize ${levels[l] ? LV[l] : 'text-slate-400 bg-white border border-slate-200'}`}>{l}</button>)}</div>
        </div>
        <ul className="divide-y divide-slate-100 max-h-[560px] overflow-y-auto scroll-thin font-mono text-[12px]">
          {events.filter((e) => levels[e.level]).map((e) => (
            <li key={e.id} className="px-5 py-2 flex gap-3 items-start">
              <span className="text-slate-400 shrink-0 tabular-nums">{new Date(e.ts).toLocaleTimeString('en-IN', { hour12: false })}</span>
              <span className={`shrink-0 rounded px-1.5 text-[10.5px] uppercase ${LV[e.level]}`}>{e.level}</span>
              <span className="shrink-0 w-20 text-slate-500">{e.step}</span>
              <span className="text-slate-800 whitespace-pre-wrap break-words font-sans text-[12.5px]">{e.message}</span>
            </li>
          ))}
          {run.status === 'running' && <li className="px-5 py-2 text-slate-400 flex items-center gap-2"><Loader2 size={12} className="animate-spin" />waiting for next event…</li>}
        </ul>
      </div>
    </div>
  )
}

export default function AgentActivity() {
  const { status, start, tick } = useAgent()
  const runs = useFetch(() => api.get('/agent/runs'), [tick, status?.running])
  const [sel, setSel] = useState(null)
  const [err, setErr] = useState(null)
  const [opts, setOpts] = useState({ use_llm: true, skip_discovery: false, max_docs: 12 })
  const current = sel || status?.run_id || runs.data?.[0]?.id
  return (
    <>
      <PageHeader title="Agent Activity" subtitle="Live execution of the stateful pipeline: Discover → Filter → Read documents → Evaluate clients → Brief → Draft → Await approval.">
        <label className="flex items-center gap-1.5 text-[12.5px] text-slate-600"><input type="checkbox" checked={opts.use_llm} onChange={(e) => setOpts((o) => ({ ...o, use_llm: e.target.checked }))} />Use LLM</label>
        <label className="flex items-center gap-1.5 text-[12.5px] text-slate-600"><input type="checkbox" checked={opts.skip_discovery} onChange={(e) => setOpts((o) => ({ ...o, skip_discovery: e.target.checked }))} />Skip GeM sync</label>
        <label className="flex items-center gap-1.5 text-[12.5px] text-slate-600">Docs<input type="number" min={0} max={50} className="input w-16 py-1" value={opts.max_docs} onChange={(e) => setOpts((o) => ({ ...o, max_docs: +e.target.value }))} /></label>
        <button className="btn-primary" disabled={status?.running} onClick={async () => { setErr(null); try { setSel(await start(opts)) } catch (e) { setErr(e.message) } }}><Play size={14} />Run agent</button>
      </PageHeader>
      <ErrorBox error={err} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_280px] gap-4">
        <div>{current ? <RunView key={current} runId={current} /> : <div className="card"><Empty title="No runs yet">Press “Run Tender Intelligence Agent” to start.</Empty></div>}</div>
        <div className="card self-start">
          <div className="card-h"><span className="card-t">Run history</span></div>
          <ul className="divide-y divide-slate-100 max-h-[640px] overflow-y-auto scroll-thin">
            {runs.data?.map((r) => (
              <li key={r.id}><button onClick={() => setSel(r.id)} className={`w-full text-left px-4 py-2.5 hover:bg-slate-50 ${r.id === current ? 'bg-blue-50/60' : ''}`}>
                <div className="flex items-center justify-between"><span className="text-[13px] font-medium">#{r.id} <span className="text-slate-500 font-normal">{r.trigger.split(':')[0]}</span></span><Badge tone={r.status === 'running' ? 'blue' : r.status === 'completed' ? 'green' : r.status === 'failed' ? 'red' : 'amber'}>{r.status.replaceAll('_', ' ')}</Badge></div>
                <div className="text-[11.5px] text-slate-500 mt-0.5">{fmtDate(r.started_at)} · {dur(r.started_at, r.finished_at)}</div>
              </button></li>
            ))}
          </ul>
        </div>
      </div>
    </>
  )
}
