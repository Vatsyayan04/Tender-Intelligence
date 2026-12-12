import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Search, FileText, FileSearch, RefreshCw, ScanSearch, ExternalLink, ShieldCheck, AlertTriangle, History, Download, ArrowLeft, PanelsTopLeft, SendHorizontal, Sparkles, Loader2 } from 'lucide-react'
import { api, qs } from '../api'
import { useAgent } from '../App'
import { useFetch, Spinner, ErrorBox, PageHeader, Badge, OriginBadge, DeadlinePill, ScoreBar, EligBadge, Drawer, Field, SourceLink, Empty, fmtIST, fmtINR, fmtDate, ago, methodLabel } from '../components/ui'

const ANALYSIS_FIELDS = [
  ['min_turnover_lakh', 'Minimum avg. annual turnover', (v) => typeof v === 'number' ? `₹${v.toLocaleString('en-IN')} lakh` : v],
  ['experience_years', 'Years of past experience', (v) => typeof v === 'number' ? `${v} year(s)` : v],
  ['mse_exemption', 'MSE relaxation'], ['startup_exemption', 'Startup relaxation'],
  ['documents_required', 'Documents required from seller', (v) => Array.isArray(v) ? v.join(', ') : v],
  ['estimated_value_inr', 'Estimated bid value', (v) => typeof v === 'number' ? fmtINR(v) : v],
  ['emd_required', 'EMD required'], ['emd_amount', 'EMD amount', (v) => typeof v === 'number' ? (v ? fmtINR(v) : '₹0 (not required)') : v],
  ['epbg_required', 'ePBG required'], ['tender_fee', 'Tender fee'],
  ['make_in_india', 'Make in India (MII) preference'], ['mse_purchase_preference', 'MSE purchase preference'],
  ['delivery_locations', 'Consignee location(s)', (v) => Array.isArray(v) ? v.join(', ') : v],
  ['delivery_days', 'Delivery period (days)'], ['past_performance', 'Past performance requirement'],
  ['type_of_bid', 'Bid type'], ['evaluation_method', 'Evaluation method'], ['bid_to_ra', 'Reverse auction enabled'],
  ['inspection', 'Inspection required'], ['offer_validity', 'Bid offer validity'],
]
const CLAIM_SECTIONS = [
  ['procurement_requirements', 'Procurement requirements'], ['technical_specifications', 'Technical specifications'],
  ['mandatory_certifications', 'Mandatory certifications'], ['eligibility_conditions', 'Eligibility conditions'],
  ['submission_instructions', 'Submission instructions'], ['disqualification_conditions', 'Potential disqualification conditions'],
  ['delivery_requirements', 'Delivery requirements'],
]

function StatusVal({ f, render }) {
  if (!f || f.status === 'not_specified') return <span className="text-slate-400 italic">Not specified</span>
  const v = render ? render(f.value) : (typeof f.value === 'object' ? JSON.stringify(f.value) : String(f.value))
  return <>{v}{f.status === 'requires_verification' && <Badge tone="amber" className="ml-2">Requires verification</Badge>}{f.note && <span className="ml-2 text-[11px] text-slate-400">({f.note})</span>}</>
}

function PageChip({ source, onOpen }) {
  if (!source?.page) return null
  return (
    <button onClick={() => onOpen(source)} title={`Show ${source.document || 'document'}, page ${source.page}`}
      className="ml-2 inline-flex items-center gap-1 rounded-md bg-blue-50 px-1.5 py-0.5 text-[11px] font-medium text-blue-700 ring-1 ring-inset ring-blue-200 hover:bg-blue-100 align-middle">
      <FileText size={10} />p.{source.page}
    </button>
  )
}

// Split view: the bid PDF on the left, extracted terms and AI findings on the right; page chips jump the viewer.
function DocWorkspace({ t, onClose }) {
  const docs = (t.documents || []).filter((d) => d.status !== 'failed')
  const [docId, setDocId] = useState(docs.find((d) => d.filename?.includes('Bidding'))?.id || docs[0]?.id)
  const [page, setPage] = useState(1)
  const [tab, setTab] = useState('terms')
  const [question, setQuestion] = useState('')
  const [qa, setQa] = useState([])
  const [asking, setAsking] = useState(false)
  const a = t.analysis || {}
  const ask = async (e) => {
    e.preventDefault()
    const q = question.trim()
    if (!q || asking || !docId) return
    setAsking(true); setTab('ask'); setQuestion('')
    try { const r = await api.post(`/documents/${docId}/ask`, { question: q }); setQa((x) => [...x, r]) }
    catch (err) { setQa((x) => [...x, { question: q, error: err.message }]) }
    finally { setAsking(false) }
  }
  useEffect(() => {
    const h = (e) => { if (e.key === 'Escape') { e.stopImmediatePropagation(); onClose() } }
    window.addEventListener('keydown', h, true)
    return () => window.removeEventListener('keydown', h, true)
  }, [onClose])
  const open = (src) => {
    const d = docs.find((x) => x.filename === src.document) || docs.find((x) => x.id === docId)
    if (d) { setDocId(d.id); setPage(src.page) }
  }
  const doc = docs.find((d) => d.id === docId)
  const claims = CLAIM_SECTIONS.flatMap(([k, label]) => (a[k]?.value || []).map((c) => ({ ...c, section: label })))
  const verified = claims.filter((c) => c.status === 'verified').length
  const fields = ANALYSIS_FIELDS.filter(([k]) => a[k])
  return (
    createPortal(<div className="fixed inset-0 z-50 bg-canvas flex flex-col" role="dialog" aria-modal="true" aria-label="Document workspace">
      <div className="h-14 shrink-0 bg-white border-b border-slate-200 px-5 flex items-center gap-3">
        <button className="btn-ghost" onClick={onClose}><ArrowLeft size={15} />Back</button>
        <div className="min-w-0 flex-1">
          <div className="text-[14px] font-semibold text-slate-900 truncate">{t.title}</div>
          <div className="text-[11.5px] text-slate-500 font-mono">{t.bid_no} · {t.organization || t.ministry}</div>
        </div>
        {claims.length > 0 && <Badge tone="blue"><ShieldCheck size={11} />{verified}/{claims.length} findings verified on the cited page</Badge>}
        {t.source_url && <a className="btn-secondary" href={t.source_url} target="_blank" rel="noreferrer"><ExternalLink size={14} />Open on GeM</a>}
      </div>
      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[minmax(0,1.35fr)_minmax(380px,1fr)] gap-4 p-4">
        <div className="card flex flex-col min-h-0 overflow-hidden">
          <div className="flex items-center gap-2 px-3 py-2 border-b border-slate-100 overflow-x-auto">
            {docs.map((d) => (
              <button key={d.id} onClick={() => { setDocId(d.id); setPage(1) }}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[12.5px] whitespace-nowrap ${d.id === docId ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
                <FileText size={13} />{d.filename}<span className={d.id === docId ? 'text-blue-100' : 'text-slate-400'}>· {d.pages}p</span>
              </button>
            ))}
            <span className="ml-auto text-[12px] text-slate-500 whitespace-nowrap pl-3">Page {page}{doc?.pages ? ` of ${doc.pages}` : ''}</span>
            {doc && <a className="btn-ghost" href={`/api/documents/${doc.id}/file`} target="_blank" rel="noreferrer" title="Open PDF in a new tab"><Download size={14} /></a>}
          </div>
          {doc ? <iframe key={`${doc.id}-${page}`} title={doc.filename} src={`/api/documents/${doc.id}/file#page=${page}`} className="flex-1 w-full bg-slate-100" />
            : <Empty icon={FileText} title="No cached document" />}
        </div>
        <div className="card flex flex-col min-h-0 overflow-hidden">
          <div className="flex gap-1 p-2 border-b border-slate-100">
            {[['terms', `Key terms (${fields.length})`], ['findings', `AI findings (${claims.length})`], ['ask', `Ask${qa.length ? ` (${qa.length})` : ''}`]].map(([k, label]) => (
              <button key={k} onClick={() => setTab(k)} className={`flex-1 rounded-lg px-3 py-2 text-[13px] font-medium ${tab === k ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>{label}</button>
            ))}
          </div>
          <div className="flex-1 overflow-y-auto scroll-thin p-4">
            {tab === 'ask' ? (
              <div className="space-y-3">
                <p className="rounded-xl bg-slate-50 border border-slate-100 p-3 text-[12px] text-slate-600 leading-relaxed">Answers come only from <strong>{doc?.filename}</strong>. Each citation is checked against the page text; if the document does not say, the answer is <em>Not specified</em>.</p>
                {qa.length === 0 && !asking && <Empty icon={Sparkles} title="Ask about this bid document">e.g. “What documents must the seller upload?” or “What is the delivery period?”</Empty>}
                {qa.map((x, i) => (
                  <div key={i} className="space-y-2">
                    <div className="ml-auto max-w-[85%] w-fit rounded-2xl rounded-br-md bg-blue-600 px-3.5 py-2 text-[13px] text-white">{x.question}</div>
                    <div className="rounded-2xl rounded-bl-md border border-slate-200 bg-white p-3.5">
                      {x.error ? <div className="text-[13px] text-red-700">{x.error}</div> : (
                        <>
                          <div className="flex items-center gap-2 mb-1.5">
                            <Sparkles size={13} className="text-blue-600" />
                            {x.status === 'verified' && <Badge tone="green"><ShieldCheck size={11} />Citations verified</Badge>}
                            {x.status === 'requires_verification' && <Badge tone="amber"><AlertTriangle size={11} />Requires verification</Badge>}
                            {x.status === 'not_found' && <Badge tone="slate">Not in this document</Badge>}
                          </div>
                          <div className="text-[13px] text-slate-800 leading-relaxed whitespace-pre-wrap">{x.answer}</div>
                          {x.citations?.length > 0 && (
                            <ul className="mt-2.5 space-y-1.5">
                              {x.citations.map((c, j) => (
                                <li key={j} className="text-[11.5px] text-slate-500 flex gap-1.5 items-start">
                                  <PageChip source={c} onOpen={open} />
                                  <span className={`italic ${c.status === 'verified' ? '' : 'text-amber-700'}`}>“{c.quote}”{c.status !== 'verified' && ' (not found on the page)'}</span>
                                </li>))}
                            </ul>
                          )}
                          <div className="mt-2 text-[10.5px] text-slate-400">{x.method?.replace(/^llm:/, 'Answered by ')}</div>
                        </>
                      )}
                    </div>
                  </div>
                ))}
                {asking && <div className="flex items-center gap-2 text-[12.5px] text-slate-500"><Loader2 size={14} className="animate-spin" />Reading the document…</div>}
              </div>
            ) : tab === 'terms' ? (
              <>
                <p className="mb-3 rounded-xl bg-slate-50 border border-slate-100 p-3 text-[12px] text-slate-600 leading-relaxed">Read deterministically from GeM’s standard bid fields. Fields the document does not state are shown as <em>Not specified</em>, never guessed.</p>
                {fields.map(([k, label, render]) => (
                  <div key={k} className="py-2.5 border-b border-slate-100 last:border-0">
                    <div className="text-[11.5px] text-slate-500">{label}</div>
                    <div className="text-[13px] text-slate-800 mt-0.5"><StatusVal f={a[k]} render={render} /><PageChip source={a[k]?.source} onOpen={open} /></div>
                  </div>
                ))}
              </>
            ) : claims.length === 0 ? <Empty icon={ScanSearch} title="No AI findings for this document" /> : (
              <>
                <p className="mb-3 rounded-xl bg-blue-50/60 border border-blue-100 p-3 text-[12px] text-slate-600 leading-relaxed">Each finding quotes the bid text. A finding is <strong>verified</strong> only when its quote is found on the cited page; otherwise it is flagged for manual review.</p>
                {CLAIM_SECTIONS.map(([k, label]) => {
                  const list = a[k]?.value || []
                  if (!list.length) return null
                  return (
                    <div key={k} className="mb-4">
                      <div className="label mb-2">{label}</div>
                      <ul className="space-y-2">
                        {list.map((c, i) => (
                          <li key={i} className="rounded-xl border border-slate-100 p-3">
                            <div className="text-[13px] text-slate-800 leading-snug">
                              {c.text}<PageChip source={c.source} onOpen={open} />
                              {c.status !== 'verified' && <Badge tone="amber" className="ml-2" title={c.note}>Requires verification</Badge>}
                            </div>
                            {c.quote && <div className="mt-1.5 border-l-2 border-slate-200 pl-2.5 text-[11.5px] italic text-slate-500">“{c.quote}”</div>}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )
                })}
              </>
            )}
          </div>
          <form onSubmit={ask} className="border-t border-slate-100 p-3 flex gap-2">
            <input className="input rounded-xl py-2" placeholder="Ask about this document…" value={question} maxLength={500}
              onChange={(e) => setQuestion(e.target.value)} aria-label="Ask a question about this document" />
            <button className="btn-primary rounded-xl px-3" disabled={asking || !question.trim()} aria-label="Ask"><SendHorizontal size={15} /></button>
          </form>
        </div>
      </div>
    </div>, document.body)
  )
}

export function TenderDetail({ id, onClose }) {
  const { data: t, error, loading, reload, setData } = useFetch(() => api.get(`/tenders/${id}`), [id])
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState(null)
  const [workspace, setWorkspace] = useState(false)
  if (loading && !t) return <Spinner />
  if (error) return <div className="p-6"><ErrorBox error={error} /></div>
  const a = t.analysis || {}
  const dates = a.important_dates?.value && typeof a.important_dates.value === 'object' ? a.important_dates.value : {}
  const run = async (what) => {
    setBusy(what); setMsg(null)
    try {
      if (what === 'analyze') setData(await api.post(`/tenders/${id}/analyze`))
      else { await api.post(`/tenders/${id}/reclassify`); await reload() }
    } catch (e) { setMsg(e.message) } finally { setBusy('') }
  }
  return (
    <div className="p-6 space-y-4">
      {workspace && <DocWorkspace t={t} onClose={() => setWorkspace(false)} />}
      <div className="pr-10">
        <div className="flex flex-wrap items-center gap-2 mb-2">
          <OriginBadge origin={t.data_origin} />
          <Badge tone="slate" className="font-mono">{t.bid_no}</Badge>
          <Badge>{t.bid_type}</Badge>
          {t.status !== 'open' && <Badge tone="slate" className="capitalize">{t.status}</Badge>}
          <DeadlinePill days={t.days_left} />
          {t.has_corrigendum && <Badge tone="orange">Corrigendum</Badge>}
        </div>
        <h2 className="text-[18px] font-semibold text-slate-900 leading-snug">{t.title}</h2>
        <div className="text-[13px] text-slate-600 mt-1">{[t.organization, t.department, t.ministry].filter(Boolean).filter((v, i, arr) => arr.indexOf(v) === i).join(' · ')}</div>
        <div className="flex flex-wrap gap-2 mt-3">
          {t.source_url && <a className="btn-secondary" href={t.source_url} target="_blank" rel="noreferrer"><ExternalLink size={14} />Open original on GeM</a>}
          {t.source === 'gem' && <button className="btn-secondary" disabled={!!busy} onClick={() => run('analyze')}><ScanSearch size={14} className={busy === 'analyze' ? 'animate-pulse' : ''} />{busy === 'analyze' ? 'Reading document…' : t.analysed ? 'Re-analyse document' : 'Analyse bid document'}</button>}
          <button className="btn-ghost" disabled={!!busy} onClick={() => run('reclassify')}><RefreshCw size={14} className={busy === 'reclassify' ? 'animate-spin' : ''} />Re-classify relevance</button>
        </div>
        {msg && <div className="mt-2"><ErrorBox error={msg} /></div>}
      </div>

      <div className="card">
        <div className="card-h"><span className="card-t">Tender overview</span><span className="text-[11px] text-slate-500">Discovered {fmtDate(t.discovered_at)} · verified {ago(t.last_verified_at)}</span></div>
        <div className="px-5 py-1">
          <Field label="Items">{t.items || '—'}</Field>
          <Field label="Quantity">{t.quantity || '—'}</Field>
          <Field label="Estimated value">{fmtINR(t.estimated_value)}{t.estimated_value_source && <span className="ml-2 text-[11px] text-slate-400 font-mono">[{t.estimated_value_source}]</span>}</Field>
          <Field label="Published">{fmtIST(t.published_at)}</Field>
          <Field label="Submission deadline">{fmtIST(t.deadline)} IST <span className="text-[11px] text-slate-400 ml-1">(current GeM listing)</span></Field>
          {Object.entries(dates).map(([k, v]) => <Field key={k} label={k} source={v.source}>{v.value}</Field>)}
          <Field label="Location">{t.location || <span className="text-slate-400 italic">Not specified</span>}</Field>
          <Field label="Source">{t.source_url ? <SourceLink url={t.source_url} label={t.source_url} /> : <span className="text-slate-500">{t.raw_listing?.imported_file ? `Uploaded file: ${t.raw_listing.imported_file}` : '—'}</span>}</Field>
        </div>
      </div>

      <div className="card">
        <div className="card-h"><span className="card-t">AI relevance classification</span><Badge tone={t.relevance_method?.startsWith('llm') ? 'blue' : 'slate'}>{t.relevance_method || 'not classified'}</Badge></div>
        <div className="p-5 space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <Badge tone={t.is_relevant ? 'green' : 'slate'}>{t.is_relevant ? 'Relevant' : 'Not relevant'}</Badge>
            <span className="text-[13px] text-slate-700">{t.sector}{t.subsector && ` · ${t.subsector}`}</span>
            <div className="w-48"><ScoreBar value={t.relevance_score || 0} /></div>
          </div>
          <p className="text-[13px] text-slate-700 leading-relaxed">{t.relevance_reasoning}</p>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-[12px]">
            <div><div className="label mb-1">Stage 1 keyword hits ({t.keyword_score})</div><div className="flex flex-wrap gap-1">{(t.keyword_hits || []).map((h, i) => <Badge key={i} tone={h.field === 'negative' ? 'red' : h.field === 'organization' ? 'violet' : 'slate'}>{h.term} {h.weight > 0 ? '+' : ''}{h.weight}</Badge>)}</div></div>
            <div><div className="label mb-1">Technologies</div><div className="flex flex-wrap gap-1">{(t.technologies || []).map((x) => <Badge key={x} tone="blue">{x}</Badge>)}{!t.technologies?.length && '—'}</div></div>
            <div><div className="label mb-1">Products / services required</div><div className="flex flex-wrap gap-1">{(t.products_services || []).map((x) => <Badge key={x}>{x}</Badge>)}{!t.products_services?.length && '—'}</div></div>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-h">
          <span className="card-t">Document intelligence</span>
          <div className="flex items-center gap-2">
            {t.analyses?.[0] && <span className="text-[11px] text-slate-500 hidden md:inline">{t.analyses.map((x) => x.method).join(' + ')}</span>}
            {t.analysed && t.documents?.length > 0 && <button className="btn-primary" onClick={() => setWorkspace(true)}><PanelsTopLeft size={14} />Open document workspace</button>}
          </div>
        </div>
        {!t.analysed ? (
          <Empty icon={FileText} title="Bid document not analysed yet">{t.source === 'gem' ? 'Use “Analyse bid document” or run the agent. The agent analyses the most relevant bids first.' : 'Upload the PDF via GeM Integration → Manual import.'}</Empty>
        ) : (
          <div className="p-5 space-y-5">
            {t.analyses.map((an) => (
              <div key={an.id} className="flex flex-wrap gap-2 text-[11.5px] text-slate-600">
                <Badge tone="slate">{an.validation.pages} pages</Badge>
                <Badge tone="slate">{an.validation.extraction_method}</Badge>
                {an.validation.llm_claims?.claims > 0 && <Badge tone="blue"><ShieldCheck size={11} />{an.validation.llm_claims.verified}/{an.validation.llm_claims.claims} AI claims verified against page text</Badge>}
                {an.validation.critical_fields_missing?.length > 0 && <Badge tone="amber"><AlertTriangle size={11} />Not stated: {an.validation.critical_fields_missing.join(', ')}</Badge>}
                {an.validation.warning && <Badge tone="red">{an.validation.warning}</Badge>}
              </div>
            ))}
            <div>
              <div className="label mb-1">Eligibility, commercial & delivery terms (deterministic extraction)</div>
              <div>{ANALYSIS_FIELDS.filter(([k]) => a[k] || ['min_turnover_lakh', 'experience_years', 'emd_required', 'make_in_india'].includes(k)).map(([k, label, render]) => (
                <Field key={k} label={label} source={a[k]?.source}><StatusVal f={a[k]} render={render} /></Field>
              ))}</div>
            </div>
            {CLAIM_SECTIONS.map(([k, label]) => {
              const claims = a[k]?.value || []
              return (
                <div key={k}>
                  <div className="label mb-1.5">{label}</div>
                  {claims.length === 0 ? <div className="text-[13px] text-slate-400 italic">Not specified</div> : (
                    <ul className="space-y-1.5">{claims.map((c, i) => (
                      <li key={i} className="text-[13px] text-slate-700 flex gap-2">
                        <span className={`mt-1.5 h-1.5 w-1.5 rounded-full shrink-0 ${c.status === 'verified' ? 'bg-emerald-500' : 'bg-amber-500'}`} />
                        <span className="flex-1">{c.text}
                          {c.source && <span className="ml-2 text-[11px] text-slate-400 font-mono">[{c.source.document ? `${c.source.document}, ` : ''}p.{c.source.page}]</span>}
                          {c.status !== 'verified' && <Badge tone="amber" className="ml-2" title={c.note}>Requires verification</Badge>}
                        </span>
                      </li>))}
                    </ul>
                  )}
                </div>
              )
            })}
          </div>
        )}
        {t.documents?.length > 0 && (
          <div className="border-t border-slate-100 px-5 py-3 flex flex-wrap gap-2">
            {t.documents.map((d) => (
              <a key={d.id} href={`/api/documents/${d.id}/file`} target="_blank" rel="noreferrer" className="btn-secondary"><Download size={13} />{d.filename} · {d.pages}p</a>
            ))}
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-h"><span className="card-t">Matching clients</span></div>
        {t.matches.length === 0 ? <Empty title="No client evaluations yet" /> : (
          <table className="w-full"><tbody>
            {t.matches.map((m) => (
              <tr key={m.id} className="hover:bg-slate-50">
                <td className="td"><Link to={`/matches/${m.id}`} className="font-medium text-slate-900 hover:text-blue-700">{m.client_name}</Link></td>
                <td className="td w-48"><ScoreBar value={m.fit_score} /></td>
                <td className="td"><EligBadge status={m.eligibility_status} /></td>
                <td className="td">{m.qualified ? <Badge tone="blue">Qualified</Badge> : <span className="text-[12px] text-slate-400">Not qualified</span>}</td>
              </tr>))}
          </tbody></table>
        )}
      </div>

      {(t.change_log?.length > 1 || t.corrigenda?.length > 0) && (
        <div className="card">
          <div className="card-h"><span className="card-t flex items-center gap-1.5"><History size={14} />Change tracking</span></div>
          <ul className="px-5 py-3 space-y-1.5 text-[12.5px]">
            {t.change_log.map((c, i) => <li key={i} className="text-slate-600"><span className="text-slate-400 mr-2">{fmtDate(c.at + 'Z')}</span><span className="font-medium text-slate-800">{c.field}</span>{c.old ? `: ${c.old} → ${c.new}` : ` — ${c.new}`}</li>)}
            {t.corrigenda?.map((c, i) => <li key={`c${i}`} className="mt-2 whitespace-pre-wrap text-slate-700 bg-orange-50 border border-orange-100 rounded-lg p-3">{c.text}</li>)}
          </ul>
        </div>
      )}
    </div>
  )
}

export default function Tenders() {
  const { id } = useParams()
  const nav = useNavigate()
  const { tick } = useAgent()
  const [sp] = useSearchParams()
  const [f, setF] = useState({ q: sp.get('q') || '', organization: '', sector: '', relevance: 'relevant', status: 'open', deadline_days: '', origin: '', sort: sp.get('sort') || 'relevance', page: 1 })
  const [qInput, setQInput] = useState(sp.get('q') || '')
  // global search / notification links navigate here with ?q= or ?sort=
  useEffect(() => {
    if (sp.has('q')) { setQInput(sp.get('q')); setF((s) => ({ ...s, q: sp.get('q'), page: 1 })) }
    if (sp.has('sort')) setF((s) => ({ ...s, sort: sp.get('sort'), page: 1 }))
  }, [sp])
  const filters = useFetch(() => api.get('/tenders/filters'), [tick])
  const { data, error, loading } = useFetch(() => api.get('/tenders' + qs({ ...f, page_size: 25 })), [JSON.stringify(f), tick])
  useEffect(() => { const h = setTimeout(() => setF((s) => ({ ...s, q: qInput, page: 1 })), 300); return () => clearTimeout(h) }, [qInput])
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value, page: 1 }))
  const pages = data ? Math.ceil(data.total / data.page_size) : 1
  return (
    <>
      <PageHeader title="Tender Explorer" subtitle="Every record links to its original GeM bid. Filter by buyer, sector, deadline and AI relevance." />
      <div className="card p-3 mb-4 flex flex-wrap gap-2 items-center">
        <div className="relative flex-1 min-w-[240px]"><Search size={15} className="absolute left-3 top-2.5 text-slate-400" /><input className="input pl-9" placeholder="Search title, bid number, buyer…" value={qInput} onChange={(e) => setQInput(e.target.value)} /></div>
        <select className="input w-auto" value={f.relevance} onChange={set('relevance')}><option value="relevant">AI: relevant</option><option value="all">All tenders</option><option value="not_relevant">Filtered out</option></select>
        <select className="input w-auto max-w-[220px]" value={f.organization} onChange={set('organization')}><option value="">All organisations</option>{filters.data?.organizations.map((o) => <option key={o}>{o}</option>)}</select>
        <select className="input w-auto" value={f.sector} onChange={set('sector')}><option value="">All sectors</option>{filters.data?.sectors.map((o) => <option key={o}>{o}</option>)}<option disabled>──────</option>{filters.data?.subsectors.map((o) => <option key={o}>{o}</option>)}</select>
        <select className="input w-auto" value={f.deadline_days} onChange={set('deadline_days')}><option value="">Any deadline</option><option value="3">Closes ≤ 3 days</option><option value="7">≤ 7 days</option><option value="14">≤ 14 days</option><option value="30">≤ 30 days</option></select>
        <select className="input w-auto" value={f.status} onChange={set('status')}><option value="open">Open</option><option value="expired">Expired</option><option value="all">Any status</option></select>
        <select className="input w-auto" value={f.origin} onChange={set('origin')}><option value="">All origins</option><option value="live_scrape">GeM live</option><option value="manual_import">Manual import</option></select>
        <select className="input w-auto" value={f.sort} onChange={set('sort')}><option value="relevance">Sort: relevance</option><option value="deadline">Sort: deadline</option><option value="newest">Sort: newest</option><option value="value">Sort: value</option></select>
      </div>
      <ErrorBox error={error} />
      <div className="card overflow-hidden">
        {loading && !data ? <Spinner /> : data?.items.length === 0 ? <Empty icon={FileSearch} title="No tenders match these filters">Run the agent to sync GeM, or widen the filters.</Empty> : (
          <table className="w-full">
            <thead><tr><th className="th">Tender</th><th className="th">Buyer</th><th className="th w-36">Relevance</th><th className="th">Best client fit</th><th className="th">Deadline</th><th className="th">Docs</th></tr></thead>
            <tbody>
              {data?.items.map((t) => (
                <tr key={t.id} className="hover:bg-slate-50 cursor-pointer" onClick={() => nav(`/tenders/${t.id}`)}>
                  <td className="td max-w-[420px]">
                    <div className="font-medium text-slate-900 line-clamp-2">{t.title}</div>
                    <div className="flex flex-wrap items-center gap-1.5 mt-1"><span className="text-[11.5px] font-mono text-slate-500">{t.bid_no}</span><OriginBadge origin={t.data_origin} />{t.subsector && <Badge tone="slate">{t.subsector}</Badge>}{t.has_corrigendum && <Badge tone="orange">Corrigendum</Badge>}</div>
                  </td>
                  <td className="td text-slate-700"><div className="line-clamp-2">{t.organization}</div><div className="text-[11px] text-slate-500 line-clamp-1">{t.ministry}</div></td>
                  <td className="td">{t.relevance_score != null ? <ScoreBar value={t.relevance_score} /> : '—'}<div className="text-[10.5px] text-slate-400 mt-0.5" title={t.relevance_method}>{methodLabel(t.relevance_method)}</div></td>
                  <td className="td">{t.best_match ? <><div className="text-[12px] text-slate-700 line-clamp-1">{t.best_match.client}</div><div className="flex items-center gap-1.5 mt-1"><span className="text-[12px] font-semibold tabular-nums">{Math.round(t.best_match.fit_score)}</span><EligBadge status={t.best_match.eligibility_status} /></div></> : <span className="text-slate-400 text-[12px]">—</span>}</td>
                  <td className="td whitespace-nowrap"><DeadlinePill days={t.days_left} /><div className="text-[11px] text-slate-500 mt-1">{fmtIST(t.deadline)}</div></td>
                  <td className="td" onClick={(e) => e.stopPropagation()}>
                    {t.analysed ? <Badge tone="green"><FileText size={11} />Analysed</Badge> : t.has_documents ? <Badge tone="slate"><FileText size={11} />Available</Badge> : <span className="text-slate-400 text-[12px]">None</span>}
                    <div className="mt-1"><SourceLink url={t.source_url} label="GeM" /></div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {data && data.total > data.page_size && (
          <div className="flex items-center justify-between px-4 py-3 border-t border-slate-100 text-[12px] text-slate-600">
            <span>{data.total} tenders</span>
            <div className="flex gap-2 items-center">
              <button className="btn-secondary" disabled={f.page <= 1} onClick={() => setF((s) => ({ ...s, page: s.page - 1 }))}>Previous</button>
              <span>Page {f.page} of {pages}</span>
              <button className="btn-secondary" disabled={f.page >= pages} onClick={() => setF((s) => ({ ...s, page: s.page + 1 }))}>Next</button>
            </div>
          </div>
        )}
      </div>
      <Drawer open={!!id} onClose={() => nav('/tenders')}>{id && <TenderDetail id={id} />}</Drawer>
    </>
  )
}
