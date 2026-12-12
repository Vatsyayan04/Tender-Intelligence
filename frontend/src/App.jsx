import { createContext, lazy, Suspense, useContext, useEffect, useRef, useState } from 'react'
import { Link, NavLink, Route, Routes, useNavigate } from 'react-router-dom'
import { LayoutDashboard, FileSearch, Building2, Target, Send, CalendarClock, Activity, Plug, Newspaper, Settings as Cog, Play, Loader2, CheckCircle2, AlertTriangle, Search, Bell, ShieldCheck } from 'lucide-react'
import { api } from './api'
const Overview = lazy(() => import('./pages/Overview'))
const Tenders = lazy(() => import('./pages/Tenders'))
const Clients = lazy(() => import('./pages/Clients'))
const Matches = lazy(() => import('./pages/Matches'))
const Outreach = lazy(() => import('./pages/Outreach'))
const Deadlines = lazy(() => import('./pages/Deadlines'))
const AgentActivity = lazy(() => import('./pages/AgentActivity'))
const Integrations = lazy(() => import('./pages/Integrations'))
const Digest = lazy(() => import('./pages/Digest'))
const Settings = lazy(() => import('./pages/Settings'))

const AgentCtx = createContext(null)
export const useAgent = () => useContext(AgentCtx)

const NAV = [
  { section: 'Intelligence' },
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/tenders', label: 'Tender Explorer', icon: FileSearch },
  { to: '/matches', label: 'Opportunity Matches', icon: Target },
  { to: '/clients', label: 'Client Intelligence', icon: Building2 },
  { section: 'Workflow' },
  { to: '/outreach', label: 'Outreach Center', icon: Send, badge: 'pending' },
  { to: '/deadlines', label: 'Deadline Tracker', icon: CalendarClock },
  { to: '/digest', label: 'Morning Digest', icon: Newspaper },
  { section: 'Operations' },
  { to: '/agent', label: 'Agent Activity', icon: Activity },
  { to: '/integrations', label: 'GeM Integration', icon: Plug },
  { to: '/settings', label: 'Settings', icon: Cog },
]

function AgentProvider({ children }) {
  const [status, setStatus] = useState(null)
  const [tick, setTick] = useState(0) // bumps when a run finishes so pages can refresh
  const wasRunning = useRef(false)
  const poll = async () => {
    try {
      const s = await api.get('/agent/status')
      setStatus(s)
      if (wasRunning.current && !s.running) setTick((t) => t + 1)
      wasRunning.current = s.running
    } catch { /* backend unreachable: keep last status */ }
  }
  useEffect(() => { poll(); const i = setInterval(poll, 3000); return () => clearInterval(i) }, [])
  const start = async (opts = {}) => {
    const r = await api.post('/agent/run', { use_llm: true, ...opts })
    wasRunning.current = true
    await poll()
    return r.run_id
  }
  return <AgentCtx.Provider value={{ status, start, tick, refresh: poll }}>{children}</AgentCtx.Provider>
}

function RunButton() {
  const { status, start } = useAgent()
  const nav = useNavigate()
  const [err, setErr] = useState(null)
  const running = status?.running
  const step = status?.last_run?.steps?.[status?.last_run?.current_step]
  return (
    <div className="flex items-center gap-3">
      {err && <span className="text-[12px] text-red-600">{err}</span>}
      {running && <span className="hidden md:flex items-center gap-1.5 text-[12px] text-slate-600"><Loader2 size={13} className="animate-spin text-blue-600" />{step?.label || 'Running'}…</span>}
      <button className="btn-primary px-4 py-2" disabled={running}
        onClick={async () => { setErr(null); try { await start(); nav('/agent') } catch (e) { setErr(e.message) } }}>
        {running ? <Loader2 size={15} className="animate-spin" /> : <Play size={15} />}
        {running ? 'Agent running' : 'Run Tender Intelligence Agent'}
      </button>
    </div>
  )
}

function Sidebar() {
  const [pending, setPending] = useState(0)
  const { tick } = useAgent()
  useEffect(() => { api.get('/drafts?status=pending').then((d) => setPending(d.counts.pending)).catch(() => {}) }, [tick])
  return (
    <aside className="w-64 shrink-0 sidebar-bg text-slate-300 flex flex-col">
      <div className="px-6 pt-6 pb-5">
        <div className="flex items-center gap-3">
          <svg width="34" height="34" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" fill="#2563EB" /><path d="M16 6 L26 24 L16 20 L6 24 Z" fill="#ffffff" /><path d="M16 6 L16 20 L6 24 Z" fill="#BFDBFE" /></svg>
          <div>
            <div className="text-white font-semibold text-[16px] tracking-tight leading-none">ANS Sentinel</div>
            <div className="text-[11px] text-blue-200/70 mt-1 tracking-wide">Tender Intelligence</div>
          </div>
        </div>
      </div>
      <nav className="flex-1 px-4 pb-4 space-y-1 overflow-y-auto" aria-label="Main">
        {NAV.map((n, i) => n.section
          ? <div key={i} className="px-3 pt-4 pb-1.5 text-[10.5px] font-semibold uppercase tracking-[0.12em] text-slate-500">{n.section}</div>
          : (
            <NavLink key={n.to} to={n.to} end={n.end}
              className={({ isActive }) => `flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13.5px] transition-all ${isActive
                ? 'bg-blue-600 text-white font-medium shadow-[0_8px_20px_-8px_rgba(37,99,235,0.8)]'
                : 'text-slate-300 hover:bg-white/[0.06] hover:text-white'}`}>
              <n.icon size={17} className="shrink-0" />
              <span className="flex-1">{n.label}</span>
              {n.badge === 'pending' && pending > 0 && <span className="rounded-full bg-amber-400 px-1.5 text-[10.5px] font-semibold text-navy-950">{pending}</span>}
            </NavLink>
          ))}
      </nav>
      <div className="m-4 rounded-xl bg-white/[0.05] border border-white/[0.07] p-3.5">
        <div className="flex items-center gap-2 text-[12px] font-medium text-white"><ShieldCheck size={14} className="text-emerald-400" />Data integrity</div>
        <p className="mt-1.5 text-[11px] leading-relaxed text-slate-400">Tenders are real GeM bids with source links. Client profiles are fictional demos. Nothing is sent without human approval.</p>
      </div>
    </aside>
  )
}

function GlobalSearch() {
  const nav = useNavigate()
  const [q, setQ] = useState('')
  return (
    <form role="search" className="relative w-full max-w-md" onSubmit={(e) => { e.preventDefault(); if (q.trim()) nav(`/tenders?q=${encodeURIComponent(q.trim())}`) }}>
      <Search size={15} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400" />
      <input className="w-full rounded-xl border border-slate-200 bg-slate-50 pl-10 pr-3 py-2 text-[13px] placeholder:text-slate-400 focus:outline-none focus:bg-white focus:ring-2 focus:ring-blue-500/25 focus:border-blue-400"
        placeholder="Search bids, buyers, items, bid numbers…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search tenders" />
    </form>
  )
}

function Notifications() {
  const { tick } = useAgent()
  const [open, setOpen] = useState(false)
  const [t, setT] = useState(null)
  useEffect(() => { api.get('/overview').then((d) => setT(d.today)).catch(() => {}) }, [tick])
  const items = t ? [
    { n: t.pending_approvals, text: 'outreach drafts await your approval', to: '/outreach' },
    { n: t.closing_3d, text: 'relevant bids close within 3 days', to: '/deadlines' },
    { n: t.review_new, text: 'new relevant tenders in the last 24 h', to: '/tenders?sort=newest' },
    { n: t.deadline_changes, text: 'deadline changes detected in 24 h', to: '/deadlines' },
  ].filter((x) => x.n > 0) : []
  const count = items.reduce((a, x) => a + x.n, 0)
  return (
    <div className="relative">
      <button className="relative h-9 w-9 rounded-xl border border-slate-200 bg-white flex items-center justify-center text-slate-600 hover:bg-slate-50"
        aria-label={`Notifications (${items.length})`} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Bell size={16} />
        {items.length > 0 && <span className="absolute -top-1 -right-1 min-w-[18px] h-[18px] rounded-full bg-red-500 px-1 text-[10px] font-semibold text-white flex items-center justify-center">{items.length}</span>}
      </button>
      {open && (
        <>
          <div className="fixed inset-0 z-30" onClick={() => setOpen(false)} />
          <div className="absolute right-0 mt-2 w-80 z-40 card p-2">
            <div className="px-3 py-2 label">Needs attention</div>
            {items.length === 0 && <div className="px-3 py-3 text-[13px] text-slate-500">Nothing needs attention right now.</div>}
            {items.map((x) => (
              <Link key={x.text} to={x.to} onClick={() => setOpen(false)} className="flex items-center gap-3 rounded-lg px-3 py-2.5 hover:bg-slate-50">
                <span className="min-w-[30px] rounded-md bg-blue-50 px-1.5 py-0.5 text-center text-[12px] font-semibold text-blue-700 tabular-nums">{x.n}</span>
                <span className="text-[13px] text-slate-700">{x.text}</span>
              </Link>
            ))}
            {count > 0 && <div className="px-3 pt-2 pb-1 text-[11px] text-slate-400">Counts come from the latest stored data.</div>}
          </div>
        </>
      )}
    </div>
  )
}

function TopBar() {
  const { status } = useAgent()
  const last = status?.last_run
  return (
    <header className="h-16 shrink-0 border-b border-slate-200/70 bg-white/80 backdrop-blur px-7 flex items-center gap-5">
      <GlobalSearch />
      <div className="hidden lg:flex items-center gap-2 text-[12px] text-slate-500 whitespace-nowrap">
        {last && !status.running && (last.status === 'completed'
          ? <><CheckCircle2 size={14} className="text-emerald-600" />Last run #{last.id} · {last.finished_at && new Date(last.finished_at).toLocaleString('en-IN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: 'short' })}</>
          : <><AlertTriangle size={14} className="text-amber-600" />Last run #{last.id}: {last.status.replaceAll('_', ' ')}</>)}
      </div>
      <div className="ml-auto flex items-center gap-3">
        <Notifications />
        <RunButton />
        <div className="hidden xl:flex items-center gap-2.5 pl-3 border-l border-slate-200">
          <div className="h-9 w-9 rounded-full bg-navy-800 text-white text-[12px] font-semibold flex items-center justify-center">ANS</div>
          <div className="leading-tight"><div className="text-[12.5px] font-medium text-slate-800">ANS Analyst</div><div className="text-[11px] text-slate-500">Bid desk</div></div>
        </div>
      </div>
    </header>
  )
}

export default function App() {
  return (
    <AgentProvider>
      <div className="flex h-full">
        <Sidebar />
        <div className="flex-1 flex flex-col min-w-0">
          <TopBar />
          <main className="flex-1 overflow-y-auto scroll-thin">
            <div className="max-w-[1440px] mx-auto px-7 py-7">
              <Suspense fallback={<div className="py-24 flex justify-center"><Loader2 size={22} className="animate-spin text-slate-400" /></div>}>
              <Routes>
                <Route path="/" element={<Overview />} />
                <Route path="/tenders" element={<Tenders />} />
                <Route path="/tenders/:id" element={<Tenders />} />
                <Route path="/matches" element={<Matches />} />
                <Route path="/matches/:id" element={<Matches />} />
                <Route path="/clients" element={<Clients />} />
                <Route path="/clients/:id" element={<Clients />} />
                <Route path="/outreach" element={<Outreach />} />
                <Route path="/deadlines" element={<Deadlines />} />
                <Route path="/agent" element={<AgentActivity />} />
                <Route path="/integrations" element={<Integrations />} />
                <Route path="/digest" element={<Digest />} />
                <Route path="/settings" element={<Settings />} />
              </Routes>
              </Suspense>
            </div>
          </main>
        </div>
      </div>
    </AgentProvider>
  )
}
