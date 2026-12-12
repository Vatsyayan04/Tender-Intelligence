import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Mail, MessageCircle, Reply, Check, X, Pencil, RefreshCw, Download, Send, RotateCcw, ShieldAlert } from 'lucide-react'
import { api, qs } from '../api'
import { useAgent } from '../App'
import { useFetch, Spinner, ErrorBox, PageHeader, Badge, EligBadge, CopyButton, Empty, fmtDate, fmtIST, download } from '../components/ui'

const CH = { email: { icon: Mail, label: 'Client email' }, whatsapp: { icon: MessageCircle, label: 'WhatsApp' }, followup: { icon: Reply, label: 'Follow-up email' } }
const ST = { pending: 'blue', approved: 'green', rejected: 'red', withdrawn: 'slate' }
const DECIDED = { approved: 'Approved', rejected: 'Rejected', withdrawn: 'Withdrawn' }

function DraftEditor({ d, onChange }) {
  const [edit, setEdit] = useState(false)
  const [subject, setSubject] = useState(d.subject)
  const [body, setBody] = useState(d.body)
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState(null)
  useEffect(() => { setSubject(d.subject); setBody(d.body); setEdit(false) }, [d.id, d.version])
  const act = async (what, fn) => { setBusy(what); setErr(null); try { onChange(await fn()) } catch (e) { setErr(e.message) } finally { setBusy('') } }
  const I = CH[d.channel].icon
  const text = (d.subject ? `Subject: ${d.subject}\n\n` : '') + d.body
  return (
    <div className="card">
      <div className="card-h">
        <div className="flex items-center gap-2"><I size={15} className="text-slate-500" /><span className="card-t">{CH[d.channel].label}</span><Badge tone={ST[d.status]} className="capitalize">{d.status}</Badge>{d.edited && <Badge>Edited</Badge>}<span className="text-[11px] text-slate-400">v{d.version} · {d.method}</span></div>
        <div className="flex gap-1.5">
          <CopyButton text={text} />
          <button className="btn-secondary" onClick={() => download(`ANS-${d.channel}-${d.bid_no.replaceAll('/', '-')}.txt`, text)}><Download size={14} />Export</button>
        </div>
      </div>
      <div className="p-5">
        <ErrorBox error={err} />
        {d.status === 'withdrawn' && d.reviewer_note && <div className="mb-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5 text-[12.5px] text-slate-700 flex gap-2"><ShieldAlert size={15} className="shrink-0 mt-0.5 text-slate-500" />{d.reviewer_note} It cannot be approved while that remains true.</div>}
        {edit ? (
          <div className="space-y-2">
            {d.channel !== 'whatsapp' && <input className="input font-medium" value={subject} onChange={(e) => setSubject(e.target.value)} />}
            <textarea className="input font-mono text-[12.5px] leading-relaxed" rows={14} value={body} onChange={(e) => setBody(e.target.value)} />
            <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={() => { setEdit(false); setSubject(d.subject); setBody(d.body) }}>Cancel</button><button className="btn-primary" disabled={!!busy} onClick={() => act('save', async () => { const r = await api.put(`/drafts/${d.id}`, { subject, body }); setEdit(false); return r })}>Save changes</button></div>
          </div>
        ) : (
          <>
            {d.subject && <div className="text-[13.5px] font-semibold text-slate-900 mb-2">{d.subject}</div>}
            <div className={`whitespace-pre-wrap text-[13px] leading-relaxed text-slate-700 ${d.channel === 'whatsapp' ? 'bg-emerald-50/60 border border-emerald-100 rounded-xl p-3 max-w-lg' : ''}`}>{d.body}</div>
          </>
        )}
      </div>
      {!edit && (
        <div className="px-5 py-3 border-t border-slate-100 flex flex-wrap items-center gap-2">
          {d.status === 'pending' && <>
            <button className="btn-success" disabled={!!busy} onClick={() => act('approve', () => api.post(`/drafts/${d.id}/approve`, {}))}><Check size={14} />Approve</button>
            <button className="btn-danger" disabled={!!busy} onClick={() => act('reject', () => api.post(`/drafts/${d.id}/reject`, {}))}><X size={14} />Reject</button>
            <button className="btn-secondary" disabled={!!busy} onClick={() => setEdit(true)}><Pencil size={14} />Edit</button>
          </>}
          {d.status !== 'pending' && <button className="btn-secondary" disabled={!!busy} onClick={() => act('reopen', () => api.post(`/drafts/${d.id}/reopen`))}><RotateCcw size={14} />Reopen</button>}
          {d.status !== 'withdrawn' && <button className="btn-ghost" disabled={!!busy} onClick={() => act('regen', () => api.post(`/drafts/${d.id}/regenerate`))}><RefreshCw size={14} className={busy === 'regen' ? 'animate-spin' : ''} />{busy === 'regen' ? 'Regenerating…' : 'Regenerate'}</button>}
          <span className="ml-auto text-[11.5px] text-slate-500">{d.decided_at ? `${DECIDED[d.status] || 'Updated'} ${fmtDate(d.decided_at)}` : `Created ${fmtDate(d.created_at)}`}</span>
        </div>
      )}
      {d.status === 'approved' && <div className="px-5 pb-3 text-[11.5px] text-slate-500 flex items-center gap-1.5"><Send size={12} />Approved for sending. This prototype records the approval only — no message is sent externally.</div>}
    </div>
  )
}

export default function Outreach() {
  const { tick } = useAgent()
  const [status, setStatus] = useState('pending')
  const { data, error, loading, setData } = useFetch(() => api.get('/drafts' + qs({ status })), [status, tick])
  const [sel, setSel] = useState(null)
  const groups = {}
  data?.items.forEach((d) => { (groups[d.match_id] ||= []).push(d) })
  const groupList = Object.values(groups)
  const active = sel && groups[sel] ? groups[sel] : groupList[0]
  const update = (nd) => setData((s) => ({ ...s, items: s.items.map((x) => x.id === nd.id ? nd : x) }))
  return (
    <>
      <PageHeader title="Outreach Center" subtitle="AI-drafted client communications on behalf of ANS. Nothing leaves the platform without explicit human approval." />
      <div className="flex gap-1 mb-4">
        {['pending', 'approved', 'rejected', 'withdrawn', ''].map((s) => (
          <button key={s} onClick={() => { setStatus(s); setSel(null) }} className={`btn ${status === s ? 'bg-navy-900 text-white' : 'bg-white border border-slate-300 text-slate-700 hover:bg-slate-50'}`}>
            {s ? s[0].toUpperCase() + s.slice(1) : 'All'}{data?.counts && s && <span className="ml-1 opacity-70 tabular-nums">{data.counts[s]}</span>}
          </button>
        ))}
      </div>
      <ErrorBox error={error} />
      {loading && !data ? <Spinner /> : !groupList.length ? <div className="card"><Empty icon={Send} title={`No ${status || ''} drafts`}>Drafts are generated for qualified matches after the brief is prepared.</Empty></div> : (
        <div className="grid grid-cols-1 lg:grid-cols-[340px_1fr] gap-4">
          <div className="space-y-2 max-h-[calc(100vh-220px)] overflow-y-auto scroll-thin pr-1">
            {groupList.map((g) => {
              const d = g[0]
              return (
                <button key={d.match_id} onClick={() => setSel(d.match_id)} className={`card w-full text-left p-3.5 ${active?.[0].match_id === d.match_id ? 'ring-2 ring-blue-500 border-transparent' : 'hover:border-slate-300'}`}>
                  <div className="text-[12px] font-medium text-blue-700">{d.client_name}</div>
                  <div className="text-[13px] font-medium text-slate-900 line-clamp-2 mt-0.5">{d.tender_title}</div>
                  <div className="flex items-center gap-1.5 mt-2 flex-wrap"><span className="text-[11px] font-mono text-slate-500">{d.bid_no}</span><EligBadge status={d.eligibility_status} /><span className="text-[11px] text-slate-500">{g.length} draft{g.length > 1 ? 's' : ''}</span></div>
                </button>
              )
            })}
          </div>
          {active && (
            <div className="space-y-4">
              <div className="card px-5 py-3.5 flex flex-wrap items-center gap-3 justify-between">
                <div><div className="text-[13px] text-slate-500">{active[0].client_name} · fit {Math.round(active[0].fit_score)}/100 · closes {fmtIST(active[0].deadline)}</div><div className="text-[14px] font-medium text-slate-900">{active[0].tender_title}</div></div>
                <div className="flex gap-2"><Link className="btn-secondary" to={`/matches/${active[0].match_id}`}>View match & brief</Link></div>
              </div>
              {active[0].eligibility_status !== 'eligible' && <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-[12.5px] text-amber-900 flex gap-2"><ShieldAlert size={15} className="shrink-0 mt-0.5" />Eligibility is not fully confirmed for this match. Drafts must not claim the client is eligible — they were generated with that constraint and checked by a guard.</div>}
              {active.sort((a, b) => ['email', 'whatsapp', 'followup'].indexOf(a.channel) - ['email', 'whatsapp', 'followup'].indexOf(b.channel)).map((d) => <DraftEditor key={d.id} d={d} onChange={update} />)}
            </div>
          )}
        </div>
      )}
    </>
  )
}
