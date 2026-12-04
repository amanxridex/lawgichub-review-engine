"""Deterministic 4-tier represented-party (`side`) resolution engine."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from .extractors import infer_document_roles
from .models import SideResolution


def _extract_caption_party(text: str, role_pattern: str) -> Optional[str]:
    """Extract a clean party name adjacent to a role label like Petitioner/Appellant/Plaintiff."""
    m = re.search(
        rf"([A-Z][A-Za-z0-9.&',\s()-]{{2,65}}?)\s*(?:,|\.\.\.|\n|\()\s*(?:the\s+)?{role_pattern}\b",
        text[:3500],
    )
    if m:
        cand = re.sub(r"\s+", " ", m.group(1)).strip(" ,.-:\n\t")
        if 3 <= len(cand) <= 75 and not re.search(
            r"\b(?:IN THE COURT|BEFORE THE|HON'BLE|VERSUS|VS|FORM\s+NO|APPEAL\s+UNDER|INCOME-TAX)\b",
            cand,
            re.I,
        ):
            return cand
    return None


def resolve_side(
    case: Dict[str, Any],
    ai_side: Optional[Dict[str, Any]] = None,
) -> SideResolution:
    """Resolve `side` using strict priority: stated -> from_document -> assumed -> not_needed.

    Fixes two known errors:
    1. Avoids marking clearly one-sided pleadings/notices/memos (`clear_from_document`) as `assumed`.
    2. Avoids inventing an adversarial client on non-adversarial court orders, in-house proofreads,
       or academic order studies (`not_needed`).
    """
    req = case.get("request") or {}
    cf = case.get("case_file") or {}
    docs = case.get("documents") or []
    req_text = (req.get("text") or "").strip()
    req_low = req_text.lower()
    explicit_side = (req.get("side") or cf.get("acting_for") or "").strip()

    first_doc = docs[0] if docs else {}
    doc_text = "\n".join((d.get("text") or "") for d in docs)
    head_text = (first_doc.get("text") or "")[:3000]
    tail_text = (first_doc.get("text") or "")[-1800:]
    low_head = head_text.lower()
    low_doc = doc_text.lower()
    roles = infer_document_roles(case)

    # ── Tier 1: Explicit request / UI button / user statement ──
    if explicit_side.lower() in {"neutral", "neutral review", "neutral / objective", "objective", "neither", "no side", "none"}:
        return SideResolution(
            reviewed_for=None,
            how="not_needed",
            other_side=None,
            reason="Explicitly requested neutral review without representing either party.",
            evidence="request.side:neutral",
            is_neutral=True,
        )

    if explicit_side:
        other = _infer_opposing_side(doc_text, explicit_side) or (ai_side or {}).get("other_side")
        return SideResolution(
            reviewed_for=explicit_side,
            how="stated",
            other_side=other,
            reason=f"Explicitly stated in request/case file as '{explicit_side}'.",
            evidence="request.side" if req.get("side") else "case_file.acting_for",
        )

    # Explicit client party stated inside `request.text` (NOT mere possessive pronouns on an uploaded reply/draft)
    m_role = re.search(
        r"\b(?:appearing\s+for|acting\s+for)\s+(?:the\s+)?([A-Za-z][A-Za-z0-9\s.&'-]{2,40}?)(?:\s+side|\s*[.,;\n]|$)",
        req_text,
        re.I,
    )
    if m_role:
        stated_p = m_role.group(1).strip()
        return SideResolution(
            reviewed_for=stated_p,
            how="stated",
            other_side=_infer_opposing_side(doc_text, stated_p) or (ai_side or {}).get("other_side"),
            reason=f"Request text states advocate appears/acts for '{stated_p}'.",
            evidence="request.text",
        )

    if re.search(
        r"\b(?:my\s+company|our\s+startup|we\s+are\s+a\s+new|for\s+my\s+client|complaint\s+i\s+(?:want|wish)\s+to\s+file)\b",
        req_low,
    ):
        party = _guess_drafting_party(doc_text, low_doc) or _extract_caption_party(head_text, r"(?:Complainant|Contractor|Service Provider|Client)") or (ai_side or {}).get("reviewed_for") or "Complainant / Drafting Client"
        other = _infer_opposing_side(doc_text, party or "") or (ai_side or {}).get("other_side")
        return SideResolution(
            reviewed_for=party,
            how="stated",
            other_side=other,
            reason="Request text explicitly states client alignment.",
            evidence="request.text",
        )

    # ── Non-adversarial / Neutral proofread / Court-order-study detection ──
    is_inhouse_article = bool(
        re.search(r"\b(?:deal\s+teams?|in-?house\s+(?:note|article|guide|Primer)|legal\s+update|compliance\s+note)\b", low_doc)
        and re.search(r"\b(?:proofread|check\s+that\s+everything|article)\b", req_low)
    )
    if is_inhouse_article:
        return SideResolution(
            reviewed_for=None,
            how="not_needed",
            other_side=None,
            reason="In-house educational/reference article without an opposing litigant; reviewed neutrally for legal accuracy.",
            evidence="in_house_article",
            is_neutral=True,
        )

    all_heads = "\n".join((d.get("text") or "")[:1500] for d in docs).lower()
    is_disposed_order_study = bool(
        roles["has_court_order"]
        and re.search(r"\b(?:disposed\s+of|pronounced\s+in\s+open\s+court|order\s+dated)\b", low_head + " " + low_doc[-1200:])
        and re.search(r"\b(?:review|explain|gaps|student|analyze|analyse)\b", req_low)
        and not re.search(r"\b(?:appeal|loopholes|draft|our\s+reply|petition|complaint|against\s+the\s+order|note\s+for\s+counsel)\b", req_low + " " + low_head)
    )
    if is_disposed_order_study:
        return SideResolution(
            reviewed_for=None,
            how="not_needed",
            other_side=None,
            reason="Disposed judicial order reviewed neutrally without acting for either party.",
            evidence="disposed_court_order",
            is_neutral=True,
        )

    # Executive government orders examined purely for legality ("kya galat h" / comparing GOs)
    is_gov_order_comparison = bool(
        len(docs) >= 2
        and all(re.search(r"\b(?:office\s+memorandum|government\s+order|notification|circular|sub-rule)\b", (d.get("text") or "")[:900], re.I) for d in docs)
        and not re.search(r"\b(?:petition|plaint|written\s+statement|agreement|contract)\b", low_doc)
    )
    if is_gov_order_comparison:
        return SideResolution(
            reviewed_for=None,
            how="not_needed",
            other_side=None,
            reason="Government notifications/office memoranda examined neutrally for statutory validity without a named drafting party.",
            evidence="government_orders_comparison",
            is_neutral=True,
        )

    # Neutral contract/lease deed without side clue in request or letterhead
    if roles["is_lease"] and not re.search(r"\b(?:landlord|lessor|tenant|lessee)\s+(?:sent|is\s+my\s+client|we\s+represent)\b", req_low):
        # Neutral residential agreement unless one side drafted it unilaterally for client protection
        if re.search(r"\b(?:both\s+sides|update|updated\s+draft|rental\s+agreement)\b", req_low):
            return SideResolution(
                reviewed_for=None,
                how="not_needed",
                other_side=None,
                reason="Neutral draft agreement without instruction on whether acting for Landlord or Tenants; mutual balance and statutory risks reviewed.",
                evidence="neutral_contract_request",
                is_neutral=True,
            )

    # ── Tier 2: Clear from document structure & drafting posture ──
    for indicator_pat, party_role, opp_role, reason_txt in (
        (r"\b(?:bail\s+(?:petition|application)|nbw[\s-]*recall|anticipatory\s+bail)\b", "Accused-Petitioners", "State / Complainant", "Bail/recall petition drafted for the accused petitioners."),
        (r"\b(?:application\s+for\s+discharge|262\s+bnss|counsel\s+for\s+the\s+accused)\b", "Accused-Applicant", "State / Prosecution", "Discharge/defence filing drafted for the accused."),
        (r"\b(?:appeal\s+under\s+section\s+246a|form\s*(?:no\.?)?\s*35|appellant[- ]assessee)\b", "Appellant-Assessee", "Revenue (Assessing Officer / Faceless Penalty Unit)", "Tax appeal paper book drafted for the appellant assessee."),
        (r"\b(?:assessee)\b", "Appellant-Assessee", "Revenue (Assessing Officer / Faceless Penalty Unit)", "Tax appeal paper book drafted for the appellant assessee."),
        (r"\bmemorandum\s+of\s+(?:the\s+)?petitioner|\bmemorial\s+(?:for|on\s+behalf\s+of)\s+(?:the\s+)?petitioner\b", "Petitioner", "Respondent / State", "Memorial authored on behalf of the Petitioner."),
        (r"\bobjections\b.*\bdecree\s+holder\b|\bdecree\s+holder.{0,40}respondent\b", "Decree Holder / Respondent", "Judgment Debtor / Applicant", "Objections drafted for the Decree Holder / Respondent."),
        (r"\bnotice\s+is\s+(?:hereby\s+)?(?:issued|sent|given)\s+(?:on\s+behalf\s+of|for)\b|\blegal\s+notice\b", "Notice Sender / Payee", "Noticee / Opposite Party", "Legal notice drafted on behalf of the sender."),
        (r"\b(?:representation|complaint)\b.{0,120}\b(?:complainant|parent|daughter|trainees|federation|board)\b|\bdear\s+sir\b.*\b(?:daughter|trainees|complaint)\b", "Complainant", "Addressee / Opposite Parties", "Representation/complaint drafted on behalf of the complainant."),
        (r"\bplaint\b.*\bplaintiff\b", "Plaintiffs", "Defendants", "Plaint drafted on behalf of the plaintiffs."),
        (r"\brti\s+application|right\s+to\s+information\b.*\b(?:public\s+information\s+officer|cpio|pio)\b", "RTI Applicant", "Public Authority / PIO", "RTI application drafted for the applicant."),
        (r"\b(?:rejoinder|cross[- ]?examination\s+of\s+io|counsel\s+for\s+accused)\b", "Accused / Defence", "Prosecution / IO", "Defence cross-examination/note drafted for the accused."),
        (r"\b(?:note\s+(?:for|to)\s+counsel)\b", "Appellant", "Respondent", "Briefing note prepared for Appellant's Counsel."),
        (r"\badvisory\s+memorandum|confidential\s+legal\s+opinion|to\s*:\s*the\s+(?:trustees|board)|introduction\b.*\btrust\b", "Advisory Addressee / Client Trust", None, "Client advisory memorandum addressed to the client trust/entity."),
    ):
        if re.search(indicator_pat, low_head + " " + all_heads + " " + tail_text.lower(), re.S):
            cap = _extract_caption_party(head_text, r"(?:Appellant|Petitioner|Plaintiff|Applicant|Complainant)") or party_role
            opp = _infer_opposing_side(doc_text, cap) or opp_role
            # Use AI name if more specific while forcing `how="from_document"`!
            ai_who = (ai_side or {}).get("reviewed_for")
            ai_other = (ai_side or {}).get("other_side")
            return SideResolution(
                reviewed_for=ai_who if (ai_who and len(ai_who) > 3 and party_role.split("/")[0].lower()[:4] in ai_who.lower()) else cap,
                how="from_document",
                other_side=ai_other if ai_other else opp,
                reason=reason_txt,
                evidence=indicator_pat[:40],
            )

    if not roles.get("is_final_judgment_or_order") and re.search(
        r"\b(?:memorandum\s+of\s+appeal|civil\s+appeal|second\s+appeal|regular\s+first\s+appeal|appellant)\b",
        low_head + " " + all_heads + " " + tail_text.lower(),
        re.S,
    ):
        cap = _extract_caption_party(head_text, r"(?:Appellant|Petitioner|Plaintiff|Applicant|Complainant)") or "Appellant"
        opp = _infer_opposing_side(doc_text, cap) or "Respondent"
        return SideResolution(
            reviewed_for=cap,
            how="from_document",
            other_side=opp,
            reason="Appeal filing prepared on behalf of the Appellant.",
            evidence="non_tax_appeal_filing",
        )

    # Also detect `our_draft` format where drafting is clearly for one party
    if first_doc.get("format") == "our_draft":
        party = _guess_drafting_party(doc_text, low_doc) or (ai_side or {}).get("reviewed_for") or "Drafting Party"
        other = _infer_opposing_side(doc_text, party) or (ai_side or {}).get("other_side")
        return SideResolution(
            reviewed_for=party,
            how="from_document",
            other_side=other,
            reason="Working draft (`our_draft`) prepared for the named filing/sending party.",
            evidence="format:our_draft",
        )

    if roles.get("is_final_judgment_or_order") and not re.search(
        r"\b(?:acting\s+for|appearing\s+for|my\s+client|we\s+represent|our\s+reply|"
        r"appeal\s+against|loopholes\s+for|note\s+for\s+counsel|draft\s+(?:an?\s+)?(?:appeal|slp|review|petition))\b",
        req_low,
    ):
        return SideResolution(
            reviewed_for=None,
            how="not_needed",
            other_side=None,
            reason="Decided court judgment/order reviewed neutrally without an instructed client party.",
            evidence="final_court_judgment",
            is_neutral=True,
        )

    # ── Tier 3: Assumed with explicit disclosure (e.g. one-sided commercial clause without side stated) ──
    if roles["is_contract"] or re.search(r"\bwritten\s+statement\b", low_head):
        party = _guess_drafting_party(doc_text, low_doc) or (ai_side or {}).get("reviewed_for") or "Granting / Drafting Party"
        other = _infer_opposing_side(doc_text, party) or (ai_side or {}).get("other_side")
        return SideResolution(
            reviewed_for=party,
            how="assumed",
            other_side=other,
            reason="Request did not specify the client; review assumes the perspective of the drafting/protected party based on document framing.",
            evidence="assumed_from_framing",
        )

    # ── Tier 4: Fallback ──
    if ai_side and ai_side.get("how") in {"stated", "from_document", "assumed", "not_needed"}:
        return SideResolution(
            reviewed_for=ai_side.get("reviewed_for"),
            how=ai_side["how"],
            other_side=ai_side.get("other_side"),
            reason=ai_side.get("reason") or "Inferred from case context.",
        )

    return SideResolution(
        reviewed_for=None,
        how="not_needed",
        other_side=None,
        reason="No specific client side stated; issues evaluated neutrally.",
        is_neutral=True,
    )


def _guess_drafting_party(doc_text: str, low_doc: str) -> Optional[str]:
    for pat in (
        r"(?:on\s+behalf\s+of|for)\s+(?:our\s+client\s+)?([A-Z][A-Za-z0-9.&',\s()-]{2,55})",
        r"Petitioner\s*[:\-]\s*([A-Z][A-Za-z0-9.&',\s()-]{2,55})",
        r"Complainant\s*[:\-]\s*([A-Z][A-Za-z0-9.&',\s()-]{2,55})",
    ):
        m = re.search(pat, doc_text[:4000])
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ,.;\n")
            if len(val) >= 3:
                return val
    return None


def _infer_opposing_side(doc_text: str, party: str) -> Optional[str]:
    m = re.search(
        r"\b(?:VERSUS|VS\.?|V\.)\s*\n+\s*([A-Z][^\n]{3,80})",
        doc_text[:3500],
        re.IGNORECASE,
    )
    if m:
        opp = re.sub(r"\s+", " ", m.group(1)).strip(" ,.;")
        if opp and party.lower() not in opp.lower():
            return opp
    return None
