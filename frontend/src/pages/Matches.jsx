import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Target, FileText, Download, RefreshCw, Send, ExternalLink, Info } from 'lucide-react'
import { api, qs } from '../api'
import { useAgent } from '../App'
import { useFetch, Spinner, ErrorBox, PageHeader, Badge, EligBadge, ScoreBar, ScoreRing, DeadlinePill, Drawer, CheckIcon, Markdown, CopyButton, Empty, fmtIST, OriginBadge, FictionalBadge, download } from '../components/ui'

const COMP_LABEL = {
  capability: 'Product & technical capability', eligibility: 'Mandatory eligibility & certifications', experience: 'Relevant prior experience',
  financial: 'Financial & contract capacity', geographic: 'Geographic & delivery feasibility', strategic: 'Strategic relevance',
}

export function MatchDetail({ id }) {
  const { data: m, error, loading, setData } = useFetch(() => api.get(`/matches/${id}`), [id])
  const [tab, setTab] = useState('analysis')
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState(null)
  const nav = useNavigate()
  if (loading && !m) return <Spinner />
  if (error) return <div className="p-6"><ErrorBox error={error} /></div>
  const act = async (what) => {
    setBusy(what); setErr(null)
    try { setData(await api.post(`/matches/${id}/${what}`)); if (what === 'brief') setTab('brief') } catch (e) { setErr(e.message) } finally { setBusy('') }
  }
  const maxPts = Object.values(m.breakdown || {}).reduce((a, b) => a + b.weight, 0) || 100
  return (
    <div className="p-6 space-y-4">
      <div className="flex gap-5 items-start pr-10">
        <ScoreRing value={m.fit_score} size={76} />
        <div className="flex-1 min-w-0">
          <div className="flex flex-wrap gap-2 mb-1.5"><EligBadge status={m.eligibility_status} long />{m.qualified ? <Badge tone="blue">Qualified opportunity</Badge> : <Badge>Not qualified</Badge>}<DeadlinePill days={m.days_left} /><OriginBadge origin={m.data_origin} /></div>
          <h2 className="text-[17px] font-semibold text-slate-900 leading-snug">{m.tender_title}</h2>
          <div className="text-[13px] text-slate-600 mt-0.5"><span className="font-mono">{m.bid_no}</span> · {m.organization} · closes {fmtIST(m.deadline)} IST</div>
          <div className="text-[13px] text-slate-800 mt-1.5 flex items-center gap-2">For <Link to={`/clients/${m.client_id}`} className="font-medium link">{m.client_name}</Link>{m.client_fictional && <FictionalBadge />}</div>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <Link to={`/tenders/${m.tender_id}`} className="btn-secondary"><FileText size={14} />Tender analysis</Link>
        {m.source_url && <a href={m.source_url} target="_blank" rel="noreferrer" className="btn-secondary"><ExternalLink size={14} />Original on GeM</a>}
        {m.eligibility_status !== 'ineligible' && <button className="btn-secondary" disabled={!!busy} onClick={() => act('brief')}><RefreshCw size={14} className={busy === 'brief' ? 'animate-spin' : ''} />{m.brief ? 'Regenerate brief' : 'Generate brief'}</button>}
        {m.eligibility_status !== 'ineligible' && <button className="btn-secondary" disabled={!!busy} onClick={async () => { await act('drafts'); nav('/outreach') }}><Send size={14} />{m.draft_count ? 'Open outreach drafts' : 'Draft outreach'}</button>}
      </div>
      <ErrorBox error={err} />

      <div className="flex gap-1 border-b border-slate-200">
        {[['analysis', 'Fit analysis'], ['brief', 'Opportunity brief']].map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={`px-3 py-2 text-[13px] font-medium border-b-2 -mb-px ${tab === k ? 'border-blue-600 text-blue-700' : 'border-transparent text-slate-500 hover:text-slate-800'}`}>{l}</button>
        ))}
      </div>

      {tab === 'analysis' ? (
        <>
          <div className="card">
            <div className="card-h"><span className="card-t">Score breakdown</span><span className="text-[11px] text-slate-500">{m.method}</span></div>
            <div className="p-5 space-y-3.5">
              {Object.entries(m.breakdown || {}).map(([k, b]) => (
                <div key={k}>
                  <div className="flex justify-between text-[12.5px] mb-1"><span className="font-medium text-slate-800">{COMP_LABEL[k]} <span className="text-slate-400 font-normal">· weight {b.weight}%</span></span><span className="tabular-nums font-semibold text-slate-900">{b.points} <span className="text-slate-400 font-normal">/ {Math.round((b.weight / maxPts) * 100)}</span></span></div>
                  <div className="h-2 rounded-full bg-slate-100 overflow-hidden"><div className="h-full rounded-full bg-blue-600" style={{ width: `${b.score * 100}%` }} /></div>
                  <div className="text-[12px] text-slate-500 mt-1 leading-snug">{b.note}</div>
                </div>
              ))}
            </div>
          </div>
          <div className="card">
            <div className="card-h"><span className="card-t">Mandatory eligibility checks</span><EligBadge status={m.eligibility_status} long /></div>
            <ul className="divide-y divide-slate-100">
              {m.eligibility_checks.map((c, i) => (
                <li key={i} className="px-5 py-2.5 flex gap-3 items-start">
                  <CheckIcon status={c.status} />
                  <div className="flex-1 text-[13px]"><span className="font-medium text-slate-800">{c.check}</span>{!c.mandatory && <span className="text-[11px] text-slate-400 ml-1">(preference)</span>}<div className="text-slate-600 text-[12.5px]">{c.detail}</div></div>
                  {c.evidence && <span className="text-[11px] font-mono text-slate-400 shrink-0">{c.evidence}</span>}
                </li>
              ))}
            </ul>
          </div>
          <div className="grid md:grid-cols-2 gap-4">
            <div className="card"><div className="card-h"><span className="card-t">Matching capabilities</span></div><ul className="p-5 space-y-1 text-[13px] text-slate-700 list-disc pl-9">{m.matching_capabilities.length ? m.matching_capabilities.map((x, i) => <li key={i}>{x}</li>) : <li className="list-none -ml-4 text-slate-400">None identified</li>}</ul></div>
            <div className="card"><div className="card-h"><span className="card-t">Missing requirements</span></div><ul className="p-5 space-y-1 text-[13px] text-slate-700 list-disc pl-9">{m.missing_requirements.length ? m.missing_requirements.map((x, i) => <li key={i}>{x}</li>) : <li className="list-none -ml-4 text-slate-400">None</li>}</ul></div>
            <div className="card"><div className="card-h"><span className="card-t">Risks & uncertainties</span></div><ul className="p-5 space-y-1 text-[13px] text-slate-700 list-disc pl-9">{m.risks.length ? m.risks.map((x, i) => <li key={i}>{x}</li>) : <li className="list-none -ml-4 text-slate-400">None identified</li>}</ul></div>
            <div className="card"><div className="card-h"><span className="card-t">Supporting evidence</span></div><ul className="p-5 space-y-1.5 text-[12.5px] text-slate-700">{m.evidence.map((e, i) => <li key={i}><span className="font-medium">{e.claim}:</span> {e.detail} {e.source && <span className="font-mono text-[11px] text-slate-400 break-all">[{e.source}]</span>}</li>)}</ul></div>
          </div>
          <div className="card p-5 flex gap-3 items-start"><Info size={16} className="text-blue-600 mt-0.5 shrink-0" /><div><div className="label mb-1">Recommended next action</div><div className="text-[13.5px] text-slate-800">{m.recommended_action}</div><div className="text-[12.5px] text-slate-500 mt-2">{m.reasoning}</div></div></div>
        </>
      ) : m.brief ? (
        <div className="card">
          <div className="card-h"><span className="card-t">Opportunity brief</span>
            <div className="flex gap-2"><span className="text-[11px] text-slate-500 self-center">{m.brief.method}</span><CopyButton text={m.brief.markdown} /><button className="btn-secondary" onClick={() => download(`ANS-brief-${m.bid_no.replaceAll('/', '-')}.md`, m.brief.markdown, 'text/markdown')}><Download size={14} />Export .md</button><button className="btn-secondary" onClick={() => window.print()}>Print / PDF</button></div>
          </div>
          <div className="p-6"><Markdown text={m.brief.markdown} /></div>
        </div>
      ) : <div className="card"><Empty icon={FileText} title="No brief yet">{m.eligibility_status === 'ineligible' ? 'Briefs are not generated for matches blocked by a confirmed eligibility failure.' : 'Generate a brief from the verified tender facts.'}</Empty></div>}
    </div>
  )
}

export default function Matches() {
  const { id } = useParams()
  const nav = useNavigate()
  const { tick } = useAgent()
  const [f, setF] = useState({ client_id: '', qualified: 'yes', eligibility: '', min_score: '' })
  const clients = useFetch(() => api.get('/clients'), [])
  const { data, error, loading } = useFetch(() => api.get('/matches' + qs(f)), [JSON.stringify(f), tick])
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }))
  return (
    <>
      <PageHeader title="Opportunity Matches" subtitle="Hybrid, explainable scoring: weighted capability, eligibility, experience, financial, geographic and strategic fit." />
      <div className="card p-3 mb-4 flex flex-wrap gap-2">
        <select className="input w-auto" value={f.client_id} onChange={set('client_id')}><option value="">All clients</option>{clients.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
        <select className="input w-auto" value={f.qualified} onChange={set('qualified')}><option value="yes">Qualified only</option><option value="">All evaluated pairs</option></select>
        <select className="input w-auto" value={f.eligibility} onChange={set('eligibility')}><option value="">Any eligibility</option><option value="eligible">Eligible</option><option value="potentially_eligible">Verification required</option><option value="ineligible">Ineligible</option></select>
        <select className="input w-auto" value={f.min_score} onChange={set('min_score')}><option value="">Any score</option><option value="40">Fit ≥ 40</option><option value="55">Fit ≥ 55</option><option value="70">Fit ≥ 70</option></select>
      </div>
      <ErrorBox error={error} />
      <div className="card overflow-hidden">
        {loading && !data ? <Spinner /> : !data?.length ? <Empty icon={Target} title="No matches for these filters">Matches are produced when the agent evaluates relevant tenders against client profiles.</Empty> : (
          <table className="w-full">
            <thead><tr><th className="th w-12">#</th><th className="th">Opportunity</th><th className="th">Client</th><th className="th w-44">Fit score</th><th className="th">Eligibility</th><th className="th">Deadline</th><th className="th">Brief / drafts</th></tr></thead>
            <tbody>
              {data.map((m, i) => (
                <tr key={m.id} className="hover:bg-slate-50 cursor-pointer" onClick={() => nav(`/matches/${m.id}`)}>
                  <td className="td text-slate-400 tabular-nums">{i + 1}</td>
                  <td className="td max-w-[420px]"><div className="font-medium text-slate-900 line-clamp-2">{m.tender_title}</div><div className="text-[11.5px] text-slate-500 mt-0.5"><span className="font-mono">{m.bid_no}</span> · {m.organization}</div></td>
                  <td className="td text-slate-700">{m.client_name}</td>
                  <td className="td"><ScoreBar value={m.fit_score} /></td>
                  <td className="td"><EligBadge status={m.eligibility_status} />{!m.analysed && <div className="text-[10.5px] text-slate-400 mt-1">listing data only</div>}</td>
                  <td className="td whitespace-nowrap"><DeadlinePill days={m.days_left} /></td>
                  <td className="td">{m.has_brief ? <Badge tone="green">Brief</Badge> : <span className="text-[12px] text-slate-400">—</span>} {m.pending_drafts > 0 && <Badge tone="blue">{m.pending_drafts} pending</Badge>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <Drawer open={!!id} onClose={() => nav('/matches')} width="max-w-4xl">{id && <MatchDetail id={id} />}</Drawer>
    </>
  )
}
