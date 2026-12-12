import { Link } from 'react-router-dom'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, LabelList, PieChart, Pie, Cell, AreaChart, Area } from 'recharts'
import { FileSearch, Target, CalendarClock, Send, Radar, FileText, ArrowRight, Activity, Inbox, Clock, Hourglass, ScanSearch, History, Building2, ShieldCheck } from 'lucide-react'
import { api } from '../api'
import { useAgent } from '../App'
import { useFetch, Spinner, ErrorBox, EligBadge, ScoreBar, DeadlinePill, Empty, ago, fmtIST } from '../components/ui'

const LEVEL = { error: 'bg-red-500', warn: 'bg-amber-500', decision: 'bg-blue-600', info: 'bg-slate-300' }
// fit bands are ordinal magnitude -> one hue, light to dark
const BAND = { strong: { label: 'Strong fit', color: '#1d4ed8' }, moderate: { label: 'Moderate fit', color: '#60a5fa' }, weak: { label: 'Weak fit', color: '#bfdbfe' } }
// eligibility is a status -> reserved status colours, always shown with a text label
const ELIG = { eligible: '#059669', potentially_eligible: '#d97706', ineligible: '#dc2626' }

function Tip({ active, payload, unit }) {
  if (!active || !payload?.length) return null
  const p = payload[0].payload
  return <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 shadow-lg text-[12px]"><div className="font-medium text-slate-900">{p.label || p.name || p.day}</div><div className="text-slate-600 tabular-nums">{p.value} {unit}</div></div>
}

function Kpi({ icon: Icon, tone, label, value, sub, delta, children, to }) {
  const tones = { blue: 'bg-blue-50 text-blue-600', green: 'bg-emerald-50 text-emerald-600', violet: 'bg-violet-50 text-violet-600', amber: 'bg-amber-50 text-amber-600', sky: 'bg-sky-50 text-sky-600', slate: 'bg-slate-100 text-slate-600' }
  const body = (
    <div className="card p-5 h-full hover:border-blue-200 transition-colors">
      <div className="flex items-start gap-3.5">
        <div className={`icon-tile ${tones[tone]}`}><Icon size={20} /></div>
        <div className="min-w-0 flex-1">
          <div className="text-[12.5px] text-slate-500">{label}</div>
          <div className="text-[28px] font-semibold text-slate-900 leading-tight tabular-nums">{value}</div>
        </div>
      </div>
      <div className="mt-3 flex items-end justify-between gap-2 min-h-[28px]">
        <div className="text-[11.5px] text-slate-500 leading-snug">
          {delta != null && delta > 0 && <span className="font-semibold text-emerald-600 mr-1">+{delta} in 24 h</span>}
          {sub}
        </div>
        {children}
      </div>
    </div>
  )
  return to ? <Link to={to} className="block">{body}</Link> : body
}

function Donut({ data, colors, unit, center, centerLabel }) {
  const total = data.reduce((a, d) => a + d.value, 0)
  return (
    <div className="relative h-[180px] w-[180px] shrink-0">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie data={total ? data : [{ key: 'none', value: 1 }]} dataKey="value" innerRadius={62} outerRadius={86} paddingAngle={total ? 2 : 0} stroke="#fff" strokeWidth={2} isAnimationActive={false}>
            {(total ? data : [{ key: 'none' }]).map((d) => <Cell key={d.key} fill={total ? colors[d.key] : '#e2e8f0'} />)}
          </Pie>
          {total > 0 && <Tooltip content={<Tip unit={unit} />} />}
        </PieChart>
      </ResponsiveContainer>
      <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
        <div className="text-[26px] font-semibold text-slate-900 tabular-nums leading-none">{center ?? total}</div>
        <div className="text-[11px] text-slate-500 mt-1">{centerLabel}</div>
      </div>
    </div>
  )
}

function Legend({ rows }) {
  return (
    <ul className="flex-1 space-y-2.5 min-w-0">
      {rows.map((r) => (
        <li key={r.key} className="flex items-center gap-2.5 text-[12.5px]">
          <span className="h-2.5 w-2.5 rounded-sm shrink-0" style={{ background: r.color }} />
          <span className="flex-1 text-slate-700 truncate">{r.label}</span>
          <span className="font-semibold text-slate-900 tabular-nums">{r.value}</span>
        </li>
      ))}
    </ul>
  )
}

const TASKS = [
  ['review_new', 'New relevant tenders to review', Inbox, '/tenders?sort=newest'],
  ['closing_today', 'Bids closing today', Clock, '/deadlines'],
  ['closing_3d', 'Bids closing within 3 days', Hourglass, '/deadlines'],
  ['pending_approvals', 'Outreach drafts awaiting approval', Send, '/outreach'],
  ['awaiting_analysis', 'Relevant bids awaiting document analysis', ScanSearch, '/tenders'],
  ['deadline_changes', 'Deadline changes detected (24 h)', History, '/deadlines'],
]

export default function Overview() {
  const { tick } = useAgent()
  const { data, error, loading } = useFetch(() => api.get('/overview'), [tick])
  if (loading && !data) return <Spinner />
  if (error) return <ErrorBox error={error} />
  const k = data.kpis
  const gem = data.gem
  const hour = new Date().getHours()
  const hello = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening'
  const eligRows = ['eligible', 'potentially_eligible', 'ineligible'].map((key) => {
    const r = data.eligibility_distribution.find((x) => x.key === key)
    return { key, label: r?.name || { eligible: 'Eligible', potentially_eligible: 'Potentially eligible — verification required', ineligible: 'Ineligible' }[key], value: r?.value || 0, color: ELIG[key] }
  })
  const bandRows = data.fit_bands.map((b) => ({ ...b, label: BAND[b.key].label, color: BAND[b.key].color }))
  const trendTotal = data.trend.reduce((a, d) => a + d.value, 0)
  const trendDays = data.trend.filter((d) => d.value > 0).length  // a trend line needs at least 3 days of history

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
        <div>
          <h1 className="text-[24px] font-semibold text-slate-900 tracking-tight">{hello}</h1>
          <p className="text-[13.5px] text-slate-500 mt-1">Aerospace, defence &amp; space procurement on the Government e-Marketplace, as of {new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' })}.</p>
        </div>
        {gem && <Link to="/integrations" className="flex items-center gap-2 text-[12px] text-slate-600 card px-3.5 py-2 hover:border-blue-200">
          <span className={`h-2 w-2 rounded-full ${gem.status === 'ok' ? 'bg-emerald-500' : gem.status === 'degraded' ? 'bg-amber-500' : gem.status === 'down' ? 'bg-red-500' : 'bg-slate-300'}`} />
          GeM {gem.status === 'unknown' ? 'not yet synced' : `connected · synced ${ago(gem.last_success_at)}`}
        </Link>}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-5">
        <Kpi icon={Radar} tone="blue" label="Relevant open tenders" value={k.relevant_tenders} delta={data.deltas.relevant_24h} sub={`of ${k.open_tenders} open GeM bids`} to="/tenders">
          {trendDays >= 3 && <div className="h-8 w-24" title={`${trendTotal} relevant tenders discovered in 14 days`}>
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={data.trend} margin={{ top: 2, bottom: 0, left: 0, right: 0 }}>
                <Tooltip content={<Tip unit="relevant discovered" />} cursor={false} />
                <Area type="monotone" dataKey="value" stroke="#2563eb" strokeWidth={2} fill="#dbeafe" isAnimationActive={false} dot={false} />
              </AreaChart>
            </ResponsiveContainer>
          </div>}
        </Kpi>
        <Kpi icon={Target} tone="green" label="Qualified opportunities" value={k.high_fit} sub="tender × client matches above threshold" to="/matches" />
        <Kpi icon={FileText} tone="violet" label="Bid documents analysed" value={k.documents_analysed} delta={data.deltas.documents_24h} sub="with page-cited extraction" to="/tenders" />
        <Kpi icon={CalendarClock} tone="amber" label="Closing within 7 days" value={k.upcoming_deadlines} sub={`${data.today.closing_3d} within 3 days`} to="/deadlines" />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5 mt-5">
        <div className="card">
          <div className="card-h"><span className="card-t">Opportunity pipeline</span><Link to="/matches" className="link text-[12px]">View all</Link></div>
          <div className="p-5 flex items-center gap-6">
            <Donut data={bandRows} colors={Object.fromEntries(bandRows.map((r) => [r.key, r.color]))} unit="tender × client pairs" centerLabel="pairs evaluated" />
            <Legend rows={bandRows} />
          </div>
          <p className="px-5 pb-4 -mt-1 text-[11.5px] text-slate-500">Strong ≥ 75 · moderate 55–74 · weak &lt; 55. Fit = capability 35 · eligibility 25 · experience 15 · financial 10 · geography 10 · strategic 5 (editable in Settings).</p>
        </div>

        <div className="card">
          <div className="card-h"><span className="card-t">Today’s tasks</span><span className="text-[11px] text-slate-400">from stored data</span></div>
          <ul className="p-3 space-y-1.5">
            {TASKS.map(([key, label, Icon, to]) => {
              const n = data.today[key] || 0
              return (
                <li key={key}>
                  <Link to={to} className="flex items-center gap-3 rounded-xl border border-slate-100 px-3.5 py-2.5 hover:border-blue-200 hover:bg-blue-50/40">
                    <Icon size={15} className="text-slate-400 shrink-0" />
                    <span className="flex-1 text-[13px] text-slate-700">{label}</span>
                    <span className={`min-w-[34px] rounded-lg px-2 py-1 text-center text-[13px] font-semibold tabular-nums ${n > 0 ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-400'}`}>{n}</span>
                  </Link>
                </li>
              )
            })}
          </ul>
        </div>

        <div className="card">
          <div className="card-h"><span className="card-t">Recently discovered</span><Link to="/tenders?sort=newest" className="link text-[12px]">View all</Link></div>
          {data.recent_tenders.length === 0 ? <Empty icon={FileSearch} title="No relevant tenders yet" /> : (
            <ul className="divide-y divide-slate-100">
              {data.recent_tenders.map((t) => (
                <li key={t.id}>
                  <Link to={`/tenders/${t.id}`} className="flex items-center gap-3 px-5 py-3 hover:bg-slate-50">
                    <div className="h-9 w-9 rounded-lg bg-slate-100 text-slate-500 flex items-center justify-center shrink-0"><Building2 size={16} /></div>
                    <div className="min-w-0 flex-1">
                      <div className="text-[13px] font-medium text-slate-900 truncate">{t.title}</div>
                      <div className="text-[11.5px] text-slate-500 truncate">{t.organization || t.ministry} · {t.subsector || t.sector}</div>
                    </div>
                    <DeadlinePill days={t.days_left} />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5 mt-5">
        <div className="card xl:col-span-2">
          <div className="card-h"><span className="card-t">Top qualified opportunities</span><Link to="/matches" className="link text-[12px] flex items-center gap-1">All matches<ArrowRight size={12} /></Link></div>
          {data.recent_opportunities.length === 0 ? <Empty icon={Target} title="No qualified matches yet">Run the agent to discover GeM bids and evaluate them against client profiles.</Empty> : (
            <table className="w-full">
              <thead><tr><th className="th">Opportunity</th><th className="th">Client</th><th className="th w-40">Fit</th><th className="th">Eligibility</th><th className="th">Closes</th></tr></thead>
              <tbody>
                {data.recent_opportunities.map((m) => (
                  <tr key={m.id} className="hover:bg-slate-50">
                    <td className="td"><Link to={`/matches/${m.id}`} className="font-medium text-slate-900 hover:text-blue-700 line-clamp-1">{m.tender_title}</Link><div className="text-[11.5px] text-slate-500 font-mono mt-0.5">{m.bid_no} · {m.organization}</div></td>
                    <td className="td text-slate-700">{m.client_name}</td>
                    <td className="td"><ScoreBar value={m.fit_score} /></td>
                    <td className="td"><EligBadge status={m.eligibility_status} /></td>
                    <td className="td"><DeadlinePill days={m.days_left} /><div className="text-[11px] text-slate-500 mt-1">{fmtIST(m.deadline)}</div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <div className="card-h"><span className="card-t">Eligibility across evaluated pairs</span></div>
          <div className="p-5 flex items-center gap-5">
            <Donut data={eligRows} colors={ELIG} unit="pairs" centerLabel="pairs" />
            <Legend rows={eligRows.map((r) => ({ ...r, label: r.key === 'potentially_eligible' ? 'Verification required' : r.label }))} />
          </div>
          <p className="px-5 pb-5 text-[11.5px] text-slate-500 leading-relaxed flex gap-2"><ShieldCheck size={14} className="text-slate-400 shrink-0 mt-0.5" />A confirmed failure of a mandatory requirement excludes a match regardless of fit. Unknown requirements are never treated as met.</p>
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5 mt-5">
        <div className="card">
          <div className="card-h"><span className="card-t">Relevant tenders by subsector</span><Link to="/tenders" className="link text-[12px]">Explore</Link></div>
          <div className="p-4 h-[320px]">
            {data.sector_distribution.length === 0 ? <Empty icon={FileSearch} title="No classified tenders yet" /> : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data.sector_distribution} layout="vertical" margin={{ left: 4, right: 28, top: 4, bottom: 4 }} barCategoryGap={6}>
                  <CartesianGrid horizontal={false} stroke="#f1f5f9" />
                  <XAxis type="number" hide allowDecimals={false} />
                  <YAxis type="category" dataKey="name" width={150} tick={{ fontSize: 11.5, fill: '#475569' }} axisLine={false} tickLine={false} />
                  <Tooltip content={<Tip unit="open relevant tenders" />} cursor={{ fill: '#f8fafc' }} />
                  <Bar dataKey="value" fill="#2563eb" radius={[0, 4, 4, 0]} maxBarSize={16}>
                    <LabelList dataKey="value" position="right" style={{ fontSize: 11, fill: '#334155' }} />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-h"><span className="card-t">Recently analysed documents</span><Link to="/tenders" className="link text-[12px]">View all</Link></div>
          {data.recent_documents.length === 0 ? <Empty icon={FileText} title="No bid documents analysed yet" /> : (
            <ul className="divide-y divide-slate-100">
              {data.recent_documents.map((d) => (
                <li key={`${d.tender_id}-${d.filename}`}>
                  <Link to={`/tenders/${d.tender_id}`} className="flex items-center gap-3 px-5 py-3 hover:bg-slate-50">
                    <div className="h-9 w-9 rounded-lg bg-red-50 text-red-600 flex items-center justify-center shrink-0"><FileText size={16} /></div>
                    <div className="min-w-0 flex-1">
                      <div className="text-[13px] font-medium text-slate-900 truncate">{d.filename || d.bid_no}</div>
                      <div className="text-[11.5px] text-slate-500 truncate">{d.bid_no} · {d.pages ?? '—'} pages · {ago(d.analysed_at)}</div>
                    </div>
                    {d.claims > 0 && <span className="text-[11px] font-medium text-emerald-700 bg-emerald-50 rounded-md px-1.5 py-0.5 tabular-nums" title="AI findings verified on the cited page">{d.verified}/{d.claims} verified</span>}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="card">
          <div className="card-h"><span className="card-t">Recent agent activity</span><Link to="/agent" className="link text-[12px] flex items-center gap-1">Agent console<ArrowRight size={12} /></Link></div>
          <ul className="divide-y divide-slate-100">
            {data.recent_activity.length === 0 && <Empty icon={Activity} title="No agent activity yet" />}
            {data.recent_activity.slice(0, 7).map((e) => (
              <li key={e.id} className="px-5 py-2.5 flex gap-3 items-start">
                <span className={`mt-1.5 h-1.5 w-1.5 rounded-full shrink-0 ${LEVEL[e.level] || LEVEL.info}`} />
                <div className="flex-1 min-w-0 text-[12.5px] text-slate-700 leading-snug">{e.message}</div>
                <span className="text-[11px] text-slate-400 shrink-0 capitalize">{e.step} · {ago(e.ts)}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </>
  )
}
