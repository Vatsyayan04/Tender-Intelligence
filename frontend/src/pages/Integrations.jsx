import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Plug, Upload, FileUp, Download, Play, ShieldCheck, AlertTriangle, Terminal } from 'lucide-react'
import { api } from '../api'
import { useAgent } from '../App'
import { useFetch, Spinner, ErrorBox, PageHeader, Badge, Stat, fmtDate, ago, Empty } from '../components/ui'

function ToolConsole() {
  const [tool, setTool] = useState('search_tenders')
  const [arg, setArg] = useState('radar')
  const [out, setOut] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const needs = { search_tenders: 'keyword', get_active_tenders: null, get_tender_details: 'bid_no', get_corrigendum: 'b_id', get_award_details: 'bid_no' }
  const run = async () => {
    setBusy(true); setErr(null); setOut(null)
    try { setOut(await api.post('/gem/tool', { tool, [needs[tool] || 'keyword']: arg })) } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  const rows = out?.records || (out && !Array.isArray(out) ? null : null)
  return (
    <div className="card">
      <div className="card-h"><span className="card-t flex items-center gap-1.5"><Terminal size={14} />Connector tool console (live, read-only)</span></div>
      <div className="p-5 space-y-3">
        <div className="flex flex-wrap gap-2">
          <select className="input w-auto" value={tool} onChange={(e) => setTool(e.target.value)}>{Object.keys(needs).map((t) => <option key={t}>{t}</option>)}</select>
          {needs[tool] && <input className="input w-72" value={arg} onChange={(e) => setArg(e.target.value)} placeholder={needs[tool] === 'bid_no' ? 'GEM/2026/B/1234567' : needs[tool] === 'b_id' ? 'Internal bid id e.g. 10186132' : 'Search keyword'} />}
          <button className="btn-primary" disabled={busy} onClick={run}><Play size={14} />{busy ? 'Calling GeM…' : 'Run tool'}</button>
        </div>
        <p className="text-[11.5px] text-slate-500">Opens a real browser session to bidplus.gem.gov.in and calls the same public endpoints the portal's own page uses. Results are not stored. <span className="font-mono">download_bid_document</span> runs inside the agent's document step.</p>
        <ErrorBox error={err} />
        {busy && <Spinner label="Contacting GeM (≈10 s)…" />}
        {rows ? (
          <div className="border border-slate-200 rounded-lg overflow-hidden">
            <div className="px-3 py-2 bg-slate-50 text-[12px] text-slate-600">{out.total} ongoing bids on GeM for “{out.keyword}” · showing {rows.length}</div>
            <table className="w-full"><tbody>{rows.map((r) => (
              <tr key={r.bid_no}><td className="td font-mono text-[11.5px]">{r.bid_no}</td><td className="td">{r.title}</td><td className="td text-slate-600">{r.organization}</td><td className="td whitespace-nowrap">{r.deadline?.replace('T', ' ').slice(0, 16)}</td><td className="td"><a className="link text-[12px]" href={r.source_url} target="_blank" rel="noreferrer">PDF</a></td></tr>
            ))}</tbody></table>
          </div>
        ) : out && <pre className="bg-slate-900 text-slate-100 text-[11.5px] rounded-lg p-4 overflow-auto max-h-80">{JSON.stringify(out, null, 2)}</pre>}
      </div>
    </div>
  )
}

function ImportPanel({ onDone }) {
  const [pdf, setPdf] = useState(null)
  const [url, setUrl] = useState('')
  const [csv, setCsv] = useState(null)
  const [res, setRes] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const go = async (kind) => {
    setBusy(true); setErr(null); setRes(null)
    const fd = new FormData()
    if (kind === 'pdf') { fd.append('file', pdf); fd.append('source_url', url) } else fd.append('file', csv)
    try { setRes({ kind, ...(await api.upload(`/import/${kind}`, fd)) }); onDone?.() } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  return (
    <div className="card">
      <div className="card-h"><span className="card-t flex items-center gap-1.5"><Upload size={14} />Manual import fallback</span><Badge tone="violet">Records labelled “Manual import”</Badge></div>
      <div className="p-5 grid md:grid-cols-2 gap-6">
        <div className="space-y-2">
          <div className="text-[13px] font-medium text-slate-800">Genuine GeM bid PDF</div>
          <p className="text-[12px] text-slate-500">Upload a bid document downloaded from GeM. Bid number, dates and buyer are read from the document itself, then it is analysed, classified and matched.</p>
          <input type="file" accept="application/pdf" onChange={(e) => setPdf(e.target.files[0])} className="text-[12.5px]" />
          <input className="input" placeholder="Original tender URL (recommended)" value={url} onChange={(e) => setUrl(e.target.value)} />
          <button className="btn-primary" disabled={!pdf || busy} onClick={() => go('pdf')}><FileUp size={14} />{busy ? 'Importing & analysing…' : 'Import PDF'}</button>
        </div>
        <div className="space-y-2">
          <div className="text-[13px] font-medium text-slate-800">CSV of genuine tender records</div>
          <p className="text-[12px] text-slate-500">Required columns: bid_no, title, source_url (the original link). Optional: organization, ministry, deadline, estimated_value, location, document_url…</p>
          <input type="file" accept=".csv,text/csv" onChange={(e) => setCsv(e.target.files[0])} className="text-[12.5px]" />
          <div className="flex gap-2"><button className="btn-primary" disabled={!csv || busy} onClick={() => go('csv')}><FileUp size={14} />Import CSV</button><a className="btn-secondary" href="/api/import/csv-template"><Download size={14} />Template</a></div>
        </div>
      </div>
      {(err || res) && <div className="px-5 pb-5"><ErrorBox error={err} />{res && <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-[12.5px] text-emerald-900">
        {res.kind === 'pdf' ? <>Imported <span className="font-mono">{res.bid_no}</span> ({res.pages} pages, {res.analysis_method}){res.attached_to_live_record ? ' — attached to the existing live GeM record' : ''}. <Link className="link" to={`/tenders/${res.tender_id}`}>Open tender</Link></> : <>Created {res.created}, updated {res.updated}.{res.errors?.length > 0 && <ul className="mt-1 list-disc pl-5 text-amber-800">{res.errors.map((e) => <li key={e}>{e}</li>)}</ul>}</>}
      </div>}</div>}
    </div>
  )
}

export default function Integrations() {
  const { tick, start, status } = useAgent()
  const { data, error, loading, reload } = useFetch(() => api.get('/gem/status'), [tick])
  if (loading && !data) return <Spinner />
  if (error) return <ErrorBox error={error} />
  const s = data.source
  const st = s?.last_sync_stats || {}
  const dot = { ok: 'bg-emerald-500', degraded: 'bg-amber-500', down: 'bg-red-500', unknown: 'bg-slate-300' }[s?.status || 'unknown']
  return (
    <>
      <PageHeader title="GeM Integration" subtitle="Government e-Marketplace (BidPlus) — the primary live tender source.">
        <button className="btn-primary" disabled={status?.running} onClick={() => start()}><Play size={14} />Sync now</button>
      </PageHeader>
      <div className="card p-5 mb-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="h-10 w-10 rounded-lg bg-navy-900 flex items-center justify-center"><Plug size={18} className="text-blue-300" /></div>
            <div>
              <div className="flex items-center gap-2"><span className="text-[15px] font-semibold text-slate-900">{s?.name}</span><span className={`h-2 w-2 rounded-full ${dot}`} /><span className="text-[12px] capitalize text-slate-600">{s?.status === 'ok' ? 'Connected' : s?.status}</span></div>
              <a className="link text-[12px]" href={s?.base_url} target="_blank" rel="noreferrer">{s?.base_url}</a>
              <div className="text-[12px] text-slate-500 mt-1 max-w-2xl">{data.access_method}</div>
            </div>
          </div>
          <div className="text-right text-[12px] text-slate-600 space-y-0.5">
            <div>Last successful sync: <span className="font-medium text-slate-900">{s?.last_success_at ? `${fmtDate(s.last_success_at)} (${ago(s.last_success_at)})` : 'never'}</span></div>
            <div>Last attempt: {fmtDate(s?.last_attempt_at)}</div>
            {st.requests && <div>{st.requests} requests · {st.keywords} searches · {st.bids_seen} bids read</div>}
          </div>
        </div>
        {s?.last_error && <div className="mt-3 rounded-lg bg-amber-50 border border-amber-200 px-3 py-2 text-[12px] text-amber-900 flex gap-2"><AlertTriangle size={14} className="shrink-0 mt-0.5" />{s.last_error}</div>}
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-3 mb-4">
        <Stat label="Bids retrieved" value={data.total_bids} />
        <Stat label="Relevant" value={data.relevant} />
        <Stat label="Docs analysed" value={data.documents_analysed} />
        <Stat label="New (24h)" value={data.new_24h} />
        <Stat label="Updated (24h)" value={data.updated_24h} />
        <Stat label="Expired" value={data.expired} />
        <Stat label="Corrigenda" value={data.with_corrigendum} />
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 mb-4">
        <div className="card">
          <div className="card-h"><span className="card-t">Synchronisation history</span></div>
          {data.recent_syncs.length === 0 ? <Empty title="No syncs yet" /> : (
            <table className="w-full"><tbody>{data.recent_syncs.map((r) => (
              <tr key={r.run_id}><td className="td">#{r.run_id}</td><td className="td text-slate-600">{fmtDate(r.started_at)}</td><td className="td"><Badge tone={r.discover?.status === 'completed' ? 'green' : r.discover?.status === 'failed' ? 'red' : r.discover?.status === 'interrupted' ? 'amber' : 'slate'}>{r.discover?.status || r.status}</Badge></td><td className="td text-[12px] text-slate-600">{r.discover?.counts ? `${r.discover.counts.new ?? 0} new · ${r.discover.counts.updated ?? 0} updated · ${r.discover.counts.expired ?? 0} expired` : r.discover?.summary?.slice(0, 80)}</td></tr>
            ))}</tbody></table>
          )}
        </div>
        <div className="card">
          <div className="card-h"><span className="card-t">Synchronisation errors & warnings</span></div>
          {data.sync_errors.length === 0 ? <div className="p-5 text-[13px] text-slate-500 flex items-center gap-2"><ShieldCheck size={15} className="text-emerald-600" />No synchronisation errors recorded.</div> : (
            <ul className="divide-y divide-slate-100">{data.sync_errors.map((e) => <li key={e.id} className="px-5 py-2 text-[12.5px]"><Badge tone={e.level === 'error' ? 'red' : 'amber'}>{e.level}</Badge> <span className="text-slate-700">{e.message}</span> <span className="text-slate-400 text-[11px]">{ago(e.ts)}</span></li>)}</ul>
          )}
          <div className="px-5 py-3 border-t border-slate-100 text-[12px] text-slate-500 flex flex-wrap items-center gap-1">Registered tools: {data.tools.map((t) => <span key={t} className="font-mono text-[11px] bg-slate-100 rounded px-1">{t}()</span>)}</div>
        </div>
      </div>
      <div className="space-y-4">
        <ToolConsole />
        <ImportPanel onDone={reload} />
      </div>
    </>
  )
}
