"""Morning business-development digest, built from stored data (no LLM needed)."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from ..models import Digest, Match, OutreachDraft, Tender
from ..timeutil import now_ist
from .matching import STATUS_LABEL


def build_digest(db, trigger: str = "manual") -> Digest:
    now = now_ist()
    since = now - timedelta(hours=24)
    new_rel = db.scalars(select(Tender).where(Tender.is_relevant.is_(True), Tender.discovered_at >= since - timedelta(hours=5, minutes=30))
                         .order_by(Tender.relevance_score.desc())).all()
    best = db.scalars(select(Match).join(Tender).where(Match.qualified.is_(True), Tender.status == "open")
                      .order_by(Match.fit_score.desc())).all()[:10]
    urgent = db.scalars(select(Tender).where(Tender.is_relevant.is_(True), Tender.status == "open",
                                             Tender.deadline <= now + timedelta(days=3)).order_by(Tender.deadline)).all()
    pending = db.scalars(select(OutreachDraft).where(OutreachDraft.status == "pending")).all()

    def t_row(t):
        return {"id": t.id, "bid_no": t.bid_no, "title": t.title, "buyer": t.organization or t.ministry,
                "deadline": t.deadline.isoformat() if t.deadline else None, "relevance": t.relevance_score,
                "sector": t.sector, "url": t.source_url}

    actions = []
    for m in best[:5]:
        actions.append(f"{m.client.name}: {m.recommended_action} — {m.tender.bid_no} ({m.tender.title[:60]})")
    if pending:
        actions.append(f"Review {len(pending)} outreach drafts awaiting approval in the Outreach Center.")
    for t in urgent[:3]:
        actions.append(f"Deadline alert: {t.bid_no} closes {t.deadline:%d %b %H:%M}.")
    content = {
        "generated_at": now.isoformat(),
        "new_relevant_tenders": [t_row(t) for t in new_rel[:15]],
        "new_relevant_count": len(new_rel),
        "best_matches": [{"match_id": m.id, "client": m.client.name, "fit_score": m.fit_score,
                          "eligibility": STATUS_LABEL[m.eligibility_status], **t_row(m.tender)} for m in best],
        "urgent_deadlines": [t_row(t) for t in urgent[:15]],
        "pending_approvals": [{"draft_id": d.id, "channel": d.channel, "client": d.match.client.name,
                               "bid_no": d.match.tender.bid_no} for d in pending[:20]],
        "pending_count": len(pending),
        "recommended_actions": actions,
    }
    md = [f"# ANS Morning Digest — {now:%A, %d %B %Y}", "",
          f"**{len(new_rel)}** new relevant tenders in the last 24h · **{len(best)}** qualified matches · "
          f"**{len(urgent)}** urgent deadlines · **{len(pending)}** drafts awaiting approval", "",
          "## New relevant tenders"]
    md += [f"- {r['bid_no']} — {r['title']} ({r['buyer']}), closes {r['deadline'] or 'n/a'} — {r['url']}"
           for r in content["new_relevant_tenders"]] or ["- None in the last 24 hours"]
    md += ["", "## Best client matches"]
    md += [f"- {r['client']} × {r['bid_no']} — fit {r['fit_score']:.0f}/100, {r['eligibility']}" for r in content["best_matches"]] or ["- None"]
    md += ["", "## Urgent deadlines (≤ 3 days)"]
    md += [f"- {r['bid_no']} — {r['title']} closes {r['deadline']}" for r in content["urgent_deadlines"]] or ["- None"]
    md += ["", "## Pending outreach approvals"]
    md += [f"- Draft #{r['draft_id']} ({r['channel']}) for {r['client']} — {r['bid_no']}" for r in content["pending_approvals"]] or ["- None"]
    md += ["", "## Recommended actions"] + [f"{i}. {a}" for i, a in enumerate(actions, 1)] if actions else ["", "## Recommended actions", "- None"]
    d = Digest(trigger=trigger, content=content, markdown="\n".join(md))
    db.add(d)
    db.commit()
    return d
