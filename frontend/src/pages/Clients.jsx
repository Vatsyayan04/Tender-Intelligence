import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Building2, Plus, Pencil, Trash2, MapPin, Award, Factory, Save, X, RefreshCw } from 'lucide-react'
import { api } from '../api'
import { useAgent } from '../App'
import { useFetch, Spinner, ErrorBox, PageHeader, Badge, FictionalBadge, ScoreBar, EligBadge, DeadlinePill, Empty } from '../components/ui'

const LIST_FIELDS = [
  ['products_services', 'Products & services'], ['manufacturing_capabilities', 'Manufacturing capabilities'],
  ['certifications', 'Certifications'], ['technical_specializations', 'Technical specialisations'],
  ['previous_projects', 'Previous project experience'], ['geographic_coverage', 'Geographic coverage (states or “Pan-India”)'],
  ['keywords', 'Matching keywords'],
]
const EMPTY = {
  name: '', is_fictional: true, sector: '', description: '', products_services: [], manufacturing_capabilities: [], certifications: [],
  turnover_min_cr: null, turnover_max_cr: null, years_in_operation: null, previous_projects: [], msme_status: 'Small', startup_recognised: false,
  make_in_india_local_content_pct: null, geographic_coverage: [], headquarters: '', preferred_contract_min_lakh: null, preferred_contract_max_lakh: null,
  technical_specializations: [], keywords: [], contact_name: '', contact_email: '', contact_phone: '',
}

function ClientForm({ initial, onSave, onCancel }) {
  const [c, setC] = useState({ ...EMPTY, ...initial })
  const [err, setErr] = useState(null)
  const [saving, setSaving] = useState(false)
  const set = (k, num) => (e) => setC((s) => ({ ...s, [k]: num ? (e.target.value === '' ? null : Number(e.target.value)) : e.target.value }))
  const setList = (k) => (e) => setC((s) => ({ ...s, [k]: e.target.value.split('\n').map((x) => x.trim()).filter(Boolean) }))
  const save = async () => {
    setSaving(true); setErr(null)
    try { await onSave(c) } catch (e) { setErr(e.message) } finally { setSaving(false) }
  }
  const inp = (k, label, num, ph) => <label className="block"><span className="label">{label}</span><input className="input mt-1" type={num ? 'number' : 'text'} value={c[k] ?? ''} onChange={set(k, num)} placeholder={ph} /></label>
  return (
    <div className="p-6 space-y-4">
      <h2 className="text-[17px] font-semibold text-slate-900">{initial?.id ? `Edit ${initial.name}` : 'New client profile'}</h2>
      <ErrorBox error={err} />
      <div className="grid grid-cols-2 gap-3">
        {inp('name', 'Company name')}{inp('sector', 'Business sector')}
        <label className="col-span-2 block"><span className="label">Description</span><textarea className="input mt-1" rows={2} value={c.description} onChange={set('description')} /></label>
        {inp('turnover_min_cr', 'Annual turnover min (₹ Cr)', true)}{inp('turnover_max_cr', 'Annual turnover max (₹ Cr)', true)}
        {inp('years_in_operation', 'Years in operation', true)}
        <label className="block"><span className="label">MSME status</span><select className="input mt-1" value={c.msme_status} onChange={set('msme_status')}>{['Micro', 'Small', 'Medium', 'Not MSME'].map((x) => <option key={x}>{x}</option>)}</select></label>
        {inp('preferred_contract_min_lakh', 'Preferred contract min (₹ lakh)', true)}{inp('preferred_contract_max_lakh', 'Preferred contract max (₹ lakh)', true)}
        {inp('make_in_india_local_content_pct', 'Local content % (Make in India)', true)}{inp('headquarters', 'Headquarters')}
        <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={c.startup_recognised} onChange={(e) => setC((s) => ({ ...s, startup_recognised: e.target.checked }))} />DPIIT-recognised startup</label>
        <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={c.is_fictional} onChange={(e) => setC((s) => ({ ...s, is_fictional: e.target.checked }))} />Fictional demonstration profile</label>
        {LIST_FIELDS.map(([k, label]) => (
          <label key={k} className="block"><span className="label">{label} <span className="normal-case text-slate-400">(one per line)</span></span><textarea className="input mt-1 font-normal" rows={4} defaultValue={(c[k] || []).join('\n')} onChange={setList(k)} /></label>
        ))}
        {inp('contact_name', 'Contact name')}{inp('contact_email', 'Contact email')}
      </div>
      <div className="flex gap-2 justify-end pt-2"><button className="btn-ghost" onClick={onCancel}><X size={14} />Cancel</button><button className="btn-primary" disabled={saving || !c.name} onClick={save}><Save size={14} />{saving ? 'Saving & re-matching…' : 'Save profile'}</button></div>
    </div>
  )
}

function ClientView({ id, onEdit, onDeleted }) {
  const { data: c, error, loading, reload } = useFetch(() => api.get(`/clients/${id}`), [id])
  const [busy, setBusy] = useState(false)
  if (loading && !c) return <Spinner />
  if (error) return <ErrorBox error={error} />
  const del = async () => { if (confirm(`Delete ${c.name}? Its matches, briefs and drafts are removed too.`)) { await api.del(`/clients/${id}`); onDeleted() } }
  const qualified = c.matches.filter((m) => m.qualified)
  return (
    <div className="space-y-4">
      <div className="card p-5">
        <div className="flex items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 mb-1">{c.is_fictional && <FictionalBadge />}<Badge>{c.msme_status === 'Not MSME' ? 'Not MSME' : `MSME · ${c.msme_status}`}</Badge>{c.startup_recognised && <Badge tone="violet">DPIIT Startup</Badge>}</div>
            <h2 className="text-[19px] font-semibold text-slate-900">{c.name}</h2>
            <div className="text-[13px] text-slate-600">{c.sector}</div>
            <p className="text-[13px] text-slate-600 mt-2 max-w-3xl">{c.description}</p>
          </div>
          <div className="flex gap-2 shrink-0">
            <button className="btn-secondary" disabled={busy} onClick={async () => { setBusy(true); await api.post(`/clients/${id}/rematch`); await reload(); setBusy(false) }}><RefreshCw size={14} className={busy ? 'animate-spin' : ''} />Re-match</button>
            <button className="btn-secondary" onClick={() => onEdit(c)}><Pencil size={14} />Edit</button>
            <button className="btn-danger" onClick={del}><Trash2 size={14} /></button>
          </div>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mt-5 pt-4 border-t border-slate-100 text-[13px]">
          <div><div className="label">Turnover</div><div className="font-medium mt-0.5">₹{c.turnover_min_cr ?? '?'}–{c.turnover_max_cr ?? '?'} Cr</div></div>
          <div><div className="label">In operation</div><div className="font-medium mt-0.5">{c.years_in_operation ?? '—'} years</div></div>
          <div><div className="label">Preferred contract</div><div className="font-medium mt-0.5">₹{c.preferred_contract_min_lakh ?? '?'}–{c.preferred_contract_max_lakh ?? '?'} lakh</div></div>
          <div><div className="label">Local content</div><div className="font-medium mt-0.5">{c.make_in_india_local_content_pct ?? '—'}%</div></div>
        </div>
      </div>
      <div className="grid md:grid-cols-3 gap-4">
        <div className="card p-5"><div className="label mb-2 flex items-center gap-1.5"><Factory size={13} />Products & capabilities</div><div className="flex flex-wrap gap-1.5">{[...c.products_services, ...c.manufacturing_capabilities].map((x) => <Badge key={x}>{x}</Badge>)}</div></div>
        <div className="card p-5"><div className="label mb-2 flex items-center gap-1.5"><Award size={13} />Certifications</div><div className="flex flex-wrap gap-1.5">{c.certifications.map((x) => <Badge key={x} tone="blue">{x}</Badge>)}</div><div className="label mt-4 mb-2">Specialisations</div><div className="flex flex-wrap gap-1.5">{c.technical_specializations.map((x) => <Badge key={x}>{x}</Badge>)}</div></div>
        <div className="card p-5"><div className="label mb-2 flex items-center gap-1.5"><MapPin size={13} />Coverage · HQ {c.headquarters}</div><div className="flex flex-wrap gap-1.5">{c.geographic_coverage.map((x) => <Badge key={x}>{x}</Badge>)}</div><div className="label mt-4 mb-2">Previous projects</div><ul className="text-[12.5px] text-slate-700 list-disc pl-4 space-y-1">{c.previous_projects.map((x) => <li key={x}>{x}</li>)}</ul></div>
      </div>
      <div className="card">
        <div className="card-h"><span className="card-t">Relevant opportunities & match history</span><span className="text-[12px] text-slate-500">{qualified.length} qualified · {c.matches.length} evaluated</span></div>
        {c.matches.length === 0 ? <Empty title="No evaluations yet">Run the agent or press Re-match.</Empty> : (
          <table className="w-full"><thead><tr><th className="th">Tender</th><th className="th w-44">Fit</th><th className="th">Eligibility</th><th className="th">Deadline</th><th className="th">Status</th></tr></thead><tbody>
            {c.matches.slice(0, 40).map((m) => (
              <tr key={m.id} className="hover:bg-slate-50">
                <td className="td"><Link to={`/matches/${m.id}`} className="font-medium text-slate-900 hover:text-blue-700 line-clamp-1">{m.tender_title}</Link><div className="text-[11.5px] text-slate-500 font-mono">{m.bid_no}</div></td>
                <td className="td"><ScoreBar value={m.fit_score} /></td><td className="td"><EligBadge status={m.eligibility_status} /></td>
                <td className="td"><DeadlinePill days={m.days_left} /></td>
                <td className="td">{m.qualified ? <Badge tone="blue">Qualified</Badge> : <span className="text-[12px] text-slate-400">—</span>}</td>
              </tr>))}
          </tbody></table>
        )}
      </div>
    </div>
  )
}

export default function Clients() {
  const { id } = useParams()
  const nav = useNavigate()
  const { tick } = useAgent()
  const { data, error, loading, reload } = useFetch(() => api.get('/clients'), [tick])
  const [editing, setEditing] = useState(null)
  const sel = id ? Number(id) : data?.[0]?.id
  return (
    <>
      <PageHeader title="Client Intelligence" subtitle="Capability profiles used for eligibility checks and fit scoring. The four seeded companies are fictional demonstration profiles.">
        <button className="btn-primary" onClick={() => setEditing({})}><Plus size={15} />Add client</button>
      </PageHeader>
      <ErrorBox error={error} />
      {loading && !data ? <Spinner /> : !data?.length ? <Empty icon={Building2} title="No clients" /> : (
        <div className="grid grid-cols-1 lg:grid-cols-[300px_1fr] gap-4">
          <div className="space-y-2">
            {data.map((c) => (
              <button key={c.id} onClick={() => nav(`/clients/${c.id}`)} className={`card w-full text-left p-4 transition-colors ${c.id === sel ? 'ring-2 ring-blue-500 border-transparent' : 'hover:border-slate-300'}`}>
                <div className="font-medium text-[13.5px] text-slate-900 leading-snug">{c.name}</div>
                <div className="text-[12px] text-slate-500 mt-0.5">{c.sector}</div>
                <div className="flex items-center gap-2 mt-2">{c.is_fictional && <Badge tone="amber">Demo</Badge>}<span className="text-[11.5px] text-slate-600">{c.qualified_count} qualified · {c.match_count} evaluated</span></div>
              </button>
            ))}
          </div>
          {editing ? (
            <div className="card"><ClientForm initial={editing} onCancel={() => setEditing(null)} onSave={async (c) => {
              const saved = c.id ? await api.put(`/clients/${c.id}`, c) : await api.post('/clients', c)
              setEditing(null); await reload(); nav(`/clients/${saved.id}`)
            }} /></div>
          ) : sel && <ClientView key={`${sel}-${tick}`} id={sel} onEdit={setEditing} onDeleted={async () => { await reload(); nav('/clients') }} />}
        </div>
      )}
    </>
  )
}
