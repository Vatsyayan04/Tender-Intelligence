import { useState } from 'react'
import { Link } from 'react-router-dom'
import { CalendarClock } from 'lucide-react'
import { api, qs } from '../api'
import { useAgent } from '../App'
import { useFetch, Spinner, ErrorBox, PageHeader, Badge, EligBadge, Empty, fmtIST, SourceLink } from '../components/ui'

const URG = {
  critical: { tone: 'red', label: 'Critical · ≤ 2 days', bar: 'bg-red-600' }, high: { tone: 'orange', label: 'High · ≤ 5 days', bar: 'bg-orange-500' },
  medium: { tone: 'amber', label: 'Medium · ≤ 10 days', bar: 'bg-amber-400' }, low: { tone: 'slate', label: 'Low · > 10 days', bar: 'bg-slate-300' },
  expired: { tone: 'slate', label: 'Expired', bar: 'bg-slate-200' },
}

const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`
// days_left is fractional days (negative once closed)
function timeLeft(d) {
  const h = Math.round(Math.abs(d) * 24)
  if (d < 0) return h < 24 ? `closed ${plural(h, 'hour')} ago` : `closed ${plural(Math.floor(-d), 'day')} ago`
  if (h < 24) return `${plural(h, 'hour')} left`
  if (d < 3) return `${Math.floor(d)}d ${h - Math.floor(d) * 24}h left`
  return `${plural(Math.floor(d), 'day')} left`
}

export default function Deadlines() {
  const { tick } = useAgent()
  const [days, setDays] = useState(30)
  const [expired, setExpired] = useState(true)
  const { data, error, loading } = useFetch(() => api.get('/deadlines' + qs({ days, include_expired: expired })), [days, expired, tick])
  const counts = {}
  data?.forEach((t) => { counts[t.urgency] = (counts[t.urgency] || 0) + 1 })
  return (
    <>
      <PageHeader title="Deadline Tracker" subtitle="Submission deadlines for relevant bids, using the current GeM listing (auto-extensions and corrigenda applied).">
        <select className="input w-auto" value={days} onChange={(e) => setDays(+e.target.value)}><option value={7}>Next 7 days</option><option value={14}>Next 14 days</option><option value={30}>Next 30 days</option><option value={90}>Next 90 days</option></select>
        <label className="flex items-center gap-1.5 text-[13px] text-slate-600"><input type="checkbox" checked={expired} onChange={(e) => setExpired(e.target.checked)} />Show recently expired</label>
      </PageHeader>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mb-4">
        {Object.entries(URG).map(([k, u]) => (
          <div key={k} className="card px-4 py-3"><div className="flex items-center gap-2"><span className={`h-2.5 w-2.5 rounded-sm ${u.bar}`} /><span className="text-[12px] text-slate-600">{u.label}</span></div><div className="text-[22px] font-semibold tabular-nums mt-1">{counts[k] || 0}</div></div>
        ))}
      </div>
      <ErrorBox error={error} />
      <div className="card overflow-hidden">
        {loading && !data ? <Spinner /> : !data?.length ? <Empty icon={CalendarClock} title="No deadlines in this window" /> : (
          <table className="w-full">
            <thead><tr><th className="th w-44">Closes (IST)</th><th className="th">Tender</th><th className="th">Urgency</th><th className="th">Client opportunities</th><th className="th">Source</th></tr></thead>
            <tbody>
              {data.map((t) => {
                const u = URG[t.urgency]
                return (
                  <tr key={t.id} className={t.urgency === 'expired' ? 'opacity-60' : 'hover:bg-slate-50'}>
                    <td className="td"><div className="flex gap-2.5"><span className={`w-1 rounded-full ${u.bar}`} /><div><div className="font-medium tabular-nums">{fmtIST(t.deadline)}</div><div className="text-[11.5px] text-slate-500">{timeLeft(t.days_left)}</div></div></div></td>
                    <td className="td max-w-[420px]"><Link to={`/tenders/${t.id}`} className="font-medium text-slate-900 hover:text-blue-700 line-clamp-2">{t.title}</Link><div className="text-[11.5px] text-slate-500"><span className="font-mono">{t.bid_no}</span> · {t.organization}</div></td>
                    <td className="td"><Badge tone={u.tone}>{t.urgency === 'expired' ? 'Expired' : t.urgency[0].toUpperCase() + t.urgency.slice(1)}</Badge></td>
                    <td className="td">{t.clients.length ? t.clients.map((c) => <div key={c.match_id} className="flex items-center gap-2 text-[12px] mb-1"><Link to={`/matches/${c.match_id}`} className="link">{c.client}</Link><span className="tabular-nums font-semibold">{Math.round(c.fit_score)}</span><EligBadge status={c.eligibility_status} /></div>) : <span className="text-[12px] text-slate-400">No client fit ≥ 40</span>}</td>
                    <td className="td"><SourceLink url={t.source_url} label="GeM" /></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>
    </>
  )
}
