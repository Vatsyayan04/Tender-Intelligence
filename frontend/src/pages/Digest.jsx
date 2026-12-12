import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Newspaper, RefreshCw, Download } from 'lucide-react'
import { api } from '../api'
import { useAgent } from '../App'
import { useFetch, Spinner, ErrorBox, PageHeader, Badge, CopyButton, Empty, fmtDate, fmtIST, download, EligBadge } from '../components/ui'

export default function Digest() {
  const { tick } = useAgent()
  const { data, error, loading, setData } = useFetch(() => api.get('/digest/latest'), [tick])
  const settings = useFetch(() => api.get('/settings'), [])
  const [busy, setBusy] = useState(false)
  if (loading && !data) return <Spinner />
  if (error) return <ErrorBox error={error} />
  const c = data.content
  const sch = settings.data?.schedule
  return (
    <>
      <PageHeader title="Morning Digest" subtitle={`Daily business-development briefing${sch ? ` — scheduled ${String(sch.digest_hour).padStart(2, '0')}:${String(sch.digest_minute).padStart(2, '0')} IST` : ''}${settings.data?.scheduler?.next_run ? `, next ${fmtDate(settings.data.scheduler.next_run)}` : ''}`}>
        <CopyButton text={data.markdown} />
        <button className="btn-secondary" onClick={() => download(`ANS-digest-${data.created_at.slice(0, 10)}.md`, data.markdown, 'text/markdown')}><Download size={14} />Export</button>
        <button className="btn-primary" disabled={busy} onClick={async () => { setBusy(true); try { setData(await api.post('/digest')) } finally { setBusy(false) } }}><RefreshCw size={14} className={busy ? 'animate-spin' : ''} />Generate now</button>
      </PageHeader>
      <div className="card p-6 mb-4 bg-navy-900 border-navy-900 text-white">
        <div className="text-[12px] text-blue-200 uppercase tracking-wider">ANS Morning Digest · {fmtDate(data.created_at)} · {data.trigger}</div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-6 mt-4">
          {[['New relevant tenders (24h)', c.new_relevant_count], ['Qualified matches', c.best_matches.length], ['Urgent deadlines (≤ 3d)', c.urgent_deadlines.length], ['Drafts awaiting approval', c.pending_count]].map(([l, v]) => (
            <div key={l}><div className="text-[30px] font-semibold tabular-nums">{v}</div><div className="text-[12px] text-slate-300">{l}</div></div>
          ))}
        </div>
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <div className="card xl:col-span-2"><div className="card-h"><span className="card-t">Recommended actions</span></div>
          <ol className="p-5 space-y-2 list-decimal pl-9 text-[13px] text-slate-800">{c.recommended_actions.length ? c.recommended_actions.map((a, i) => <li key={i}>{a}</li>) : <li className="list-none -ml-4 text-slate-400">No actions</li>}</ol></div>
        <div className="card"><div className="card-h"><span className="card-t">Best client matches</span></div>
          {c.best_matches.length === 0 ? <Empty title="None" /> : <ul className="divide-y divide-slate-100">{c.best_matches.map((m) => (
            <li key={m.match_id} className="px-5 py-2.5"><Link to={`/matches/${m.match_id}`} className="text-[13px] font-medium text-slate-900 hover:text-blue-700 line-clamp-1">{m.title}</Link><div className="flex items-center gap-2 text-[12px] text-slate-600 mt-0.5">{m.client} · <span className="font-semibold tabular-nums">{Math.round(m.fit_score)}</span><EligBadge status={m.eligibility === 'Eligible based on available information' ? 'eligible' : m.eligibility.startsWith('Ineligible') ? 'ineligible' : 'potentially_eligible'} /></div></li>))}</ul>}
        </div>
        <div className="card"><div className="card-h"><span className="card-t">Urgent deadlines</span></div>
          {c.urgent_deadlines.length === 0 ? <Empty title="None in the next 3 days" /> : <ul className="divide-y divide-slate-100">{c.urgent_deadlines.map((t) => (
            <li key={t.id} className="px-5 py-2.5 flex justify-between gap-3"><Link to={`/tenders/${t.id}`} className="text-[13px] text-slate-900 hover:text-blue-700 line-clamp-1">{t.title}</Link><Badge tone="red">{fmtIST(t.deadline)}</Badge></li>))}</ul>}
        </div>
        <div className="card"><div className="card-h"><span className="card-t">Newly discovered relevant tenders</span></div>
          {c.new_relevant_tenders.length === 0 ? <Empty icon={Newspaper} title="None in the last 24 hours" /> : <ul className="divide-y divide-slate-100">{c.new_relevant_tenders.map((t) => (
            <li key={t.id} className="px-5 py-2.5"><Link to={`/tenders/${t.id}`} className="text-[13px] text-slate-900 hover:text-blue-700 line-clamp-1">{t.title}</Link><div className="text-[11.5px] text-slate-500"><span className="font-mono">{t.bid_no}</span> · {t.buyer} · closes {fmtIST(t.deadline)}</div></li>))}</ul>}
        </div>
        <div className="card"><div className="card-h"><span className="card-t">Pending outreach approvals</span><Link to="/outreach" className="link text-[12px]">Review</Link></div>
          {c.pending_approvals.length === 0 ? <Empty title="Nothing pending" /> : <ul className="divide-y divide-slate-100">{c.pending_approvals.map((d) => (
            <li key={d.draft_id} className="px-5 py-2 text-[12.5px] text-slate-700 flex justify-between"><span>{d.client} · <span className="font-mono text-[11.5px]">{d.bid_no}</span></span><Badge className="capitalize">{d.channel}</Badge></li>))}</ul>}
        </div>
      </div>
    </>
  )
}
