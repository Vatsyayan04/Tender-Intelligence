import { useEffect, useState, useCallback } from 'react'
import { CheckCircle2, AlertTriangle, XCircle, HelpCircle, ExternalLink, Radio, Upload, FlaskConical, Loader2, X, Copy, Check } from 'lucide-react'

export function useFetch(fn, deps = []) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)
  const load = useCallback(async () => {
    setLoading(true)
    try { setData(await fn()); setError(null) } catch (e) { setError(e.message) } finally { setLoading(false) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  useEffect(() => { load() }, [load])
  return { data, error, loading, reload: load, setData }
}

export const fmtDate = (iso, withTime = true) => {
  if (!iso) return '—'
  const d = new Date(iso.endsWith('Z') ? iso : iso)
  return d.toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', ...(withTime ? { hour: '2-digit', minute: '2-digit' } : {}) })
}
// tender dates are IST wall-clock without zone: format their digits as-is
export const fmtIST = (iso, withTime = true) => {
  if (!iso) return '—'
  const [d, t] = iso.split('T')
  const [y, m, day] = d.split('-')
  const mon = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][+m - 1]
  return `${day} ${mon} ${y}${withTime && t ? `, ${t.slice(0, 5)}` : ''}`
}
export const fmtINR = (v) => {
  if (v === null || v === undefined) return 'Not published'
  if (v >= 1e7) return `₹${(v / 1e7).toFixed(2)} Cr`
  if (v >= 1e5) return `₹${(v / 1e5).toFixed(2)} L`
  return `₹${Math.round(v).toLocaleString('en-IN')}`
}
export const ago = (iso) => {
  if (!iso) return '—'
  const s = (Date.now() - new Date(iso).getTime()) / 1000
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`
  return `${Math.floor(s / 86400)}d ago`
}

export function Badge({ children, tone = 'slate', className = '', title }) {
  const tones = {
    slate: 'bg-slate-100 text-slate-700 ring-slate-200', blue: 'bg-blue-50 text-blue-700 ring-blue-200',
    green: 'bg-emerald-50 text-emerald-700 ring-emerald-200', amber: 'bg-amber-50 text-amber-800 ring-amber-200',
    red: 'bg-red-50 text-red-700 ring-red-200', navy: 'bg-navy-900 text-white ring-navy-900',
    violet: 'bg-violet-50 text-violet-700 ring-violet-200', orange: 'bg-orange-50 text-orange-700 ring-orange-200',
  }
  return <span title={title} className={`inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset ${tones[tone]} ${className}`}>{children}</span>
}

export function OriginBadge({ origin }) {
  return origin === 'manual_import'
    ? <Badge tone="violet" title="Genuine record imported manually by a user"><Upload size={11} />Manual import</Badge>
    : <Badge tone="blue" title="Retrieved live from GeM BidPlus"><Radio size={11} />GeM live</Badge>
}

export function FictionalBadge() {
  return <Badge tone="amber" title="Fictional demonstration profile — not a real company"><FlaskConical size={11} />Fictional demo profile</Badge>
}

const ELIG = {
  eligible: { tone: 'green', icon: CheckCircle2, label: 'Eligible', long: 'Eligible based on available information' },
  potentially_eligible: { tone: 'amber', icon: HelpCircle, label: 'Verify', long: 'Potentially eligible — verification required' },
  ineligible: { tone: 'red', icon: XCircle, label: 'Ineligible', long: 'Ineligible based on a confirmed requirement' },
}
export function EligBadge({ status, long = false }) {
  const e = ELIG[status] || ELIG.potentially_eligible
  const I = e.icon
  return <Badge tone={e.tone} title={e.long}><I size={11} />{long ? e.long : e.label}</Badge>
}

export function CheckIcon({ status }) {
  if (status === 'pass') return <CheckCircle2 size={15} className="text-emerald-600 shrink-0" aria-label="pass" />
  if (status === 'fail') return <XCircle size={15} className="text-red-600 shrink-0" aria-label="fail" />
  return <AlertTriangle size={15} className="text-amber-600 shrink-0" aria-label="unknown" />
}

export function ScoreBar({ value, max = 100, className = '' }) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100))
  const color = value >= 70 ? 'bg-blue-700' : value >= 55 ? 'bg-blue-500' : value >= 40 ? 'bg-blue-300' : 'bg-slate-300'
  return (
    <div className={`flex items-center gap-2 ${className}`}>
      <div className="h-1.5 flex-1 rounded-full bg-slate-100 overflow-hidden"><div className={`h-full rounded-full ${color}`} style={{ width: `${pct}%` }} /></div>
      <span className="text-[12px] font-semibold tabular-nums text-slate-800 w-8 text-right">{Math.round(value)}</span>
    </div>
  )
}

export function ScoreRing({ value, size = 64 }) {
  const r = size / 2 - 5, c = 2 * Math.PI * r, pct = Math.max(0, Math.min(100, value)) / 100
  const color = value >= 70 ? '#1d4ed8' : value >= 55 ? '#3b82f6' : value >= 40 ? '#93c5fd' : '#cbd5e1'
  return (
    <svg width={size} height={size} className="shrink-0" role="img" aria-label={`Fit score ${Math.round(value)} of 100`}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#f1f5f9" strokeWidth="6" />
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={color} strokeWidth="6" strokeLinecap="round"
        strokeDasharray={`${c * pct} ${c}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      <text x="50%" y="50%" dominantBaseline="central" textAnchor="middle" className="fill-slate-900" fontSize={size / 3.6} fontWeight="700">{Math.round(value)}</text>
    </svg>
  )
}

export function DeadlinePill({ days }) {
  if (days === null || days === undefined) return <Badge>No deadline</Badge>
  if (days < 0) return <Badge tone="slate">Closed</Badge>
  if (days < 1) return <Badge tone="red">{Math.max(0, Math.round(days * 24))}h left</Badge>
  if (days <= 2) return <Badge tone="red">{Math.floor(days)}d {Math.round((days - Math.floor(days)) * 24)}h left</Badge>
  if (days <= 5) return <Badge tone="orange">{Math.floor(days)}d left</Badge>
  if (days <= 10) return <Badge tone="amber">{Math.floor(days)}d left</Badge>
  return <Badge tone="slate">{Math.floor(days)}d left</Badge>
}

export function SourceLink({ url, label = 'Original tender' }) {
  if (!url) return <span className="text-slate-400 text-[12px]">No source link</span>
  return <a href={url} target="_blank" rel="noreferrer" className="link inline-flex items-center gap-1 text-[12px]">{label}<ExternalLink size={11} /></a>
}

export function Empty({ title, children, icon: I }) {
  return (
    <div className="py-12 text-center">
      {I && <I className="mx-auto text-slate-300 mb-3" size={32} />}
      <div className="text-[14px] font-medium text-slate-700">{title}</div>
      {children && <div className="mt-1 text-[13px] text-slate-500 max-w-md mx-auto">{children}</div>}
    </div>
  )
}

export function Spinner({ label }) {
  return <div className="flex items-center gap-2 text-slate-500 text-[13px] p-6"><Loader2 className="animate-spin" size={16} />{label || 'Loading…'}</div>
}

export function ErrorBox({ error }) {
  if (!error) return null
  return <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-[13px] text-red-700">{error}</div>
}

export function PageHeader({ title, subtitle, children }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
      <div>
        <h1 className="text-[22px] font-semibold tracking-tight text-slate-900">{title}</h1>
        {subtitle && <p className="text-[13px] text-slate-500 mt-0.5">{subtitle}</p>}
      </div>
      <div className="flex items-center gap-2">{children}</div>
    </div>
  )
}

export function Drawer({ open, onClose, children, width = 'max-w-3xl' }) {
  useEffect(() => {
    const h = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [onClose])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <div className="absolute inset-0 bg-navy-950/30" onClick={onClose} />
      <div className={`relative h-full w-full ${width} bg-slate-50 shadow-2xl overflow-y-auto scroll-thin`}>
        <button onClick={onClose} className="absolute right-4 top-4 z-10 rounded-lg p-1.5 text-slate-500 hover:bg-slate-200" aria-label="Close"><X size={18} /></button>
        {children}
      </div>
    </div>
  )
}

export function CopyButton({ text, label = 'Copy' }) {
  const [ok, setOk] = useState(false)
  return (
    <button className="btn-secondary" onClick={async () => { await navigator.clipboard.writeText(text); setOk(true); setTimeout(() => setOk(false), 1500) }}>
      {ok ? <Check size={14} className="text-emerald-600" /> : <Copy size={14} />}{ok ? 'Copied' : label}
    </button>
  )
}

export function Stat({ label, value, sub, icon: I, accent }) {
  return (
    <div className="card px-5 py-4">
      <div className="flex items-center justify-between">
        <span className="label">{label}</span>
        {I && <I size={16} className={accent || 'text-slate-400'} />}
      </div>
      <div className="mt-2 text-[28px] font-semibold tracking-tight text-slate-900 tabular-nums leading-none">{value ?? '—'}</div>
      {sub && <div className="mt-1.5 text-[12px] text-slate-500">{sub}</div>}
    </div>
  )
}

export function Field({ label, children, source }) {
  return (
    <div className="py-2.5 grid grid-cols-[180px_1fr] gap-4 border-b border-slate-100 last:border-0">
      <div className="text-[12px] text-slate-500">{label}</div>
      <div className="text-[13px] text-slate-800">
        {children}
        {source && <span className="ml-2 text-[11px] text-slate-400 font-mono" title="Source reference">[{source.document ? `${source.document}, ` : ''}p.{source.page}]</span>}
      </div>
    </div>
  )
}

export function Markdown({ text }) {
  // minimal, safe markdown renderer (headings, bullets, bold, links) — no HTML injection
  const lines = (text || '').split('\n')
  const out = []
  let list = []
  const inline = (s, k) => {
    const parts = s.split(/(\*\*[^*]+\*\*|https?:\/\/\S+)/g)
    return parts.map((p, i) => p.startsWith('**') ? <strong key={`${k}-${i}`}>{p.slice(2, -2)}</strong>
      : /^https?:\/\//.test(p) ? <a key={`${k}-${i}`} className="link break-all" href={p} target="_blank" rel="noreferrer">{p}</a> : p)
  }
  const flush = (k) => { if (list.length) { out.push(<ul key={`ul${k}`}>{list}</ul>); list = [] } }
  lines.forEach((l, i) => {
    if (l.startsWith('- ')) { list.push(<li key={i}>{inline(l.slice(2), i)}</li>); return }
    flush(i)
    if (l.startsWith('# ')) out.push(<h1 key={i}>{l.slice(2)}</h1>)
    else if (l.startsWith('## ')) out.push(<h2 key={i}>{l.slice(3)}</h2>)
    else if (/^\d+\. /.test(l)) out.push(<p key={i}>{inline(l, i)}</p>)
    else if (l.trim()) out.push(<p key={i}>{inline(l, i)}</p>)
  })
  flush('end')
  return <div className="prose-brief">{out}</div>
}

export function download(filename, text, type = 'text/plain') {
  const blob = new Blob([text], { type })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  URL.revokeObjectURL(a.href)
}

export const methodLabel = (m) => {
  if (!m) return 'Not classified'
  if (m.startsWith('llm')) return m.includes('cached') ? 'AI · cached' : 'AI (LLM)'
  if (m.startsWith('rules+llm')) return 'Rules + AI'
  if (m.startsWith('template')) return m.includes('rejected') ? 'Template (AI draft rejected)' : 'Template'
  return m.startsWith('rules') ? 'Rules' : m
}
