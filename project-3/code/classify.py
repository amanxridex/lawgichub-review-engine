"""Per-tribunal load/drop classification and body identification (pure Python 3.11)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


@dataclass
class ClassificationResult:
    actual_body: str
    should_load: bool
    order_type: Optional[str]
    skip_reason: Optional[str]
    confidence: float
    reason: str
    caption_text: str = ""
    operative_text: str = ""


_RE_DEVA = re.compile(r"[\u0900-\u097f]")
_RE_ALPHA = re.compile(r"[A-Za-z]")


def detect_actual_body(folder_code: str, cleaned_text: str) -> str:
    """Resolve true adjudicating body, catching SEBI orders stored under sat/pdf/sebi."""
    fc = (folder_code or "").lower().strip()
    head = (cleaned_text or "")[:3500]
    head_up = head.upper()

    if fc in ("sat", "sebi"):
        # Genuine SAT orders have Tribunal banner at top, not just passing citation in SEBI text
        first_lines = "\n".join(head_up.splitlines()[:18])
        if re.search(
            r"BEFORE\s+THE\s+SECURITIES\s+APPELLATE\s+TRIBUNAL|"
            r"^\s*IN\s+THE\s+SECURITIES\s+APPELLATE\s+TRIBUNAL\b",
            first_lines,
            re.M,
        ):
            return "SAT"
        if (
            "SECURITIES AND EXCHANGE BOARD OF INDIA" in head_up
            or "ADJUDICATING OFFICER" in head_up
            or "WHOLE TIME MEMBER" in head_up
            or re.search(r"\b(?:WTM|ORDER|EAD)/[A-Z0-9/\-]+", head_up)
        ):
            return "SEBI"
        if re.search(r"^\s*SECURITIES\s+APPELLATE\s+TRIBUNAL\b", first_lines, re.M):
            return "SAT"
        return "SAT"
    mapping = {
        "atfp": "ATFP",
        "cci": "CCI",
        "rera": "MAHARERA",
        "tdsat": "TDSAT",
    }
    return mapping.get(fc, fc.upper() or "UNKNOWN")


def _atfp_split_and_signer(text: str) -> tuple[str, str, str]:
    """Split ATFP caption from operative order text and identify closing signer role."""
    lines = text.splitlines()
    op_start = None
    last_order_hdr = None
    coram_idx = None

    for i, ln in enumerate(lines):
        s = ln.strip()
        up = s.upper()
        if re.match(r"^CORAM\b", up):
            coram_idx = i
        if re.match(r"^(?:FINAL\s+ORDER|ORDER|JUDG(?:E)?MENT)$", up):
            last_order_hdr = i

    if last_order_hdr is not None and (coram_idx is None or last_order_hdr >= coram_idx - 2):
        op_start = last_order_hdr
    elif coram_idx is not None:
        op_start = coram_idx
    else:
        # Fallback: after last Versus/Respondent/Appeared marker
        for i, ln in enumerate(lines):
            if re.search(r"For\s+the\s+respondent|For\s+Respondent|\.\.\.\s*Respondent", ln, re.I):
                op_start = i + 1
    if op_start is None:
        op_start = min(len(lines) // 2, 20)

    caption = "\n".join(lines[:op_start]).strip()
    rest = "\n".join(lines[op_start:]).strip()

    # Trim bottom signature block from operative reasoning
    tail_lines = rest.splitlines()
    sig_start = len(tail_lines)
    signer_role = ""
    for i in range(len(tail_lines) - 1, max(-1, len(tail_lines) - 18), -1):
        s = tail_lines[i].strip()
        if re.match(r"^Registrar(?:\s*-\s*in\s*-\s*Charge|\s+Incharge)?$", s, re.I):
            signer_role = "registrar"
            sig_start = min(sig_start, max(0, i - 2))
        elif re.match(r"^(?:Acting\s+)?Chair(?:man|person)$|^Member(?:\s*\([^\)]+\))?$|^New\s+Delhi\b|^Delhi\b", s, re.I):
            if not signer_role:
                signer_role = "bench"
            sig_start = min(sig_start, max(0, i - 1))

    operative = "\n".join(tail_lines[:sig_start]).strip()
    # Strip the opening heading line + date line from operative count
    op_lines = operative.splitlines()
    while op_lines and (
        re.match(r"^(?:FINAL\s+ORDER|ORDER|JUDG(?:E)?MENT|\d{1,2}[./-]\d{1,2}[./-]\d{2,4})$", op_lines[0].strip(), re.I)
        or re.match(r"^(?:FPA|MP)-[A-Z0-9\-/]+$", op_lines[0].strip(), re.I)
    ):
        op_lines.pop(0)
    operative = "\n".join(op_lines).strip()
    return caption, operative, signer_role


def _classify_atfp(rel_path: str, cleaned: str) -> ClassificationResult:
    fname = rel_path.rsplit("/", 1)[-1].lower()
    caption, operative, signer_role = _atfp_split_and_signer(cleaned)
    op_low = operative.lower()
    op_len = len(operative)

    # 1. Explicit unreasoned covering sheets ("See separate order") or no-reason consent disposals
    if op_len <= 700 and re.search(
        r"see\s+separate\s+order|as\s+prayed,?\s+(?:this\s+)?appeal\s+is\s+disposed\s+of",
        op_low,
    ):
        return ClassificationResult(
            "ATFP", False, None, "unreasoned_order", 0.98,
            "Short unreasoned covering/as-prayed order without legal analysis.",
            caption, operative,
        )

    # 2. Registry / COVID suspension adjournments or Registrar-signed notices
    if signer_role == "registrar" and op_len < 2200:
        return ClassificationResult(
            "ATFP", False, None, "adjournment", 0.99,
            "Registrar-signed adjournment / COVID suspension listing notice.",
            caption, operative,
        )
    if op_len < 1600 and re.search(
        r"matters?\s+(?:is|are)\s+adjourned|stand\s+adjourned|suspended\s+due\s+to\s+covid|"
        r"notification\s+dated.*functioning\s+of\s+appellate\s+tribunal|"
        r"adjourned\s+to\s+\d{1,2}(?:st|nd|rd|th)?\s+[a-z]+,?\s*\d{4}",
        op_low,
    ):
        return ClassificationResult(
            "ATFP", False, None, "adjournment", 0.97,
            "Short adjournment order without merits adjudication.",
            caption, operative,
        )

    # 3. Withdrawn / infructuous short disposals
    if op_len < 1200 and re.search(
        r"dismissed\s+as\s+withdrawn|disposed\s+of\s+as\s+withdrawn|seeks\s+to\s+withdraw|rendered\s+infructuous",
        op_low,
    ):
        return ClassificationResult(
            "ATFP", False, None, "withdrawn", 0.95,
            "Withdrawal or infructuous short disposal without legal reasoning.",
            caption, operative,
        )

    # 4. Daily procedural orders (`order-*`) — must have substantive adjudicative ruling to load
    has_future_listing = bool(re.search(
        r"(?:list|listed|re-?notify|post|come\s+up|adjourn(?:ed)?)\s+(?:the\s+)?(?:appeal|appeals|matter|case|application|applications|for)?[^.\n]{0,80}(?:on|to)\s+\d{1,2}[./\s]",
        op_low,
    ) or re.search(r"orders?\s+(?:is|are)\s+reserved|reserved\s+for\s+orders?", op_low))

    has_procedural_steps = bool(re.search(
        r"time\s+is\s+granted|granted\s+.*\s+weeks|file\s+(?:the\s+)?(?:reply|rejoinder|vakalatnama|counter|reconciliation)|"
        r"remove\s+the\s+defects|cure\s+the\s+defect|issue\s+notice|notices?\s+(?:is|be)\s+issued|"
        r"legal\s+heir|substitut(?:e|ion)|final\s+arguments|seek\s+instructions|pleadings?\s+be\s+completed|"
        r"issues?\s+(?:to\s+be\s+)?(?:kept\s+)?open|left\s+open",
        op_low,
    ))

    has_final_disposition = bool(re.search(
        r"(?:appeal|appeals|petition)\s+(?:is|are|stands?)\s+(?:hereby\s+)?(?:allowed|dismissed|partly\s+allowed|set\s+aside)|"
        r"impugned\s+order\s+(?:is|stands?)\s+(?:set\s+aside|quashed|confirmed)|"
        r"stay\s+(?:is\s+)?(?:hereby\s+)?(?:granted|refused|vacated|rejected|dismissed)|"
        r"pre-?deposit\s+(?:is\s+)?(?:waived|directed|ordered)|"
        r"delay\s+(?:is|stands?)\s+(?:hereby\s+)?(?:condoned|dismissed|rejected)",
        op_low,
    ))

    if fname.startswith("order-"):
        if has_future_listing or has_procedural_steps:
            # Drop unless a reasoned stay/pre-deposit/condonation/final ruling was actually made
            if not (has_final_disposition and op_len >= 1200):
                reason_tag = "adjournment" if (op_len < 1200 and not has_procedural_steps) else "procedural_order"
                return ClassificationResult(
                    "ATFP", False, None, reason_tag, 0.95,
                    "Daily procedural/listing order without substantive merits or interim ruling.",
                    caption, operative,
                )
        if op_len < 1000 and not has_final_disposition:
            return ClassificationResult(
                "ATFP", False, None, "procedural_order", 0.92,
                "Short daily order lacking substantive adjudication.",
                caption, operative,
            )
        if has_final_disposition and op_len >= 1200:
            otype = "final" if re.search(r"(?:appeal|appeals)\s+(?:is|are|stands?)\s+(?:allowed|dismissed|set\s+aside)", op_low) else "interim"
            return ClassificationResult(
                "ATFP", True, otype, None, 0.90,
                f"Reasoned substantive ATFP {otype} order inside order-* file.",
                caption, operative,
            )
        return ClassificationResult(
            "ATFP", False, None, "procedural_order", 0.88,
            "Unclassified daily order defaulting to drop under ATFP procedural gate.",
            caption, operative,
        )

    # 5. Judgement_* files (remember atfp_s04 proved even 1p Judgement_ can be unreasoned)
    if op_len < 650 and not re.search(r"reasons?|contention|submitted\s+by|section\s+\d+", op_low):
        return ClassificationResult(
            "ATFP", False, None, "unreasoned_order", 0.92,
            "Short unreasoned judgement file.",
            caption, operative,
        )

    head_up = cleaned[:1500].upper()
    if "REVIEW" in head_up and ("REVIEW PETITION" in head_up or "REVIEW APPLICATION" in head_up):
        otype = "review"
    elif "INTERIM ORDER" in head_up and not has_final_disposition and "FINAL ORDER" not in head_up:
        otype = "interim"
    else:
        otype = "final"

    return ClassificationResult(
        "ATFP", True, otype, None, 0.96,
        f"Substantive ATFP {otype} decision with {op_len} chars of operative text.",
        caption, operative,
    )


def _classify_cci(rel_path: str, cleaned: str) -> ClassificationResult:
    low = cleaned.lower()
    head_up = cleaned[:2000].upper()
    tail_low = cleaned[-4500:].lower()

    if len(cleaned) < 5000 and re.search(r"\b(?:CORRIGENDUM|ADDENDUM|ERRATA)\b", head_up):
        return ClassificationResult(
            "CCI", False, None, "corrigendum", 0.97,
            "Short CCI corrigendum/addendum without standalone adjudication.",
        )

    is_combination = bool(
        re.search(r"\bC-\d{4}/\d{1,2}/\d+\b", cleaned[:2500])
        or "section 31(1)" in tail_low
        or "sub-section (1) of section 31" in tail_low
        or "combination" in rel_path.lower()
    ) and not ("section 43a" in head_up.lower() or "section 44" in head_up.lower())

    if not is_combination:
        # Check Section 26(1) prima facie investigation order vs 26(2)/26(6)/27 final decisions
        has_dg_report = bool(re.search(
            r"(?:dg|director\s+general)\s+submitted\s+(?:its|the)?\s*report|"
            r"investigation\s+report\s+of\s+the\s+dg|findings\s+of\s+the\s+dg|"
            r"ordered\s+to\s+be\s+closed|closed\s+forthwith",
            cleaned.lower(),
        ))
        has_final_sec = has_dg_report or bool(re.search(
            r"section\s+26\s*\(\s*2\s*\)|section\s+26\s*\(\s*6\s*\)|section\s+27\b|"
            r"sub-section\s*\(\s*2\s*\)\s+of\s+section\s+26|sub-section\s*\(\s*6\s*\)\s+of\s+section\s+26|"
            r"ordered\s+to\s+be\s+closed\s+forthwith|hereby\s+closed\s+under\s+section\s+26|"
            r"penalty\s+under\s+section\s+27|section\s+43\s*a\b|section\s+44\b",
            tail_low + "\n" + head_up.lower(),
        ))
        has_26_1_dg = bool(re.search(
            r"direct(?:s|ed)?\s+the\s+director\s+general\s*(?:\(\s*dg\s*\))?\s+to\s+cause\s+an\s+investigation|"
            r"direct(?:s|ed)?\s+the\s+dg\s+to\s+(?:cause\s+an\s+investigation|investigate)|"
            r"section\s+26\s*\(\s*1\s*\)|sub-section\s*\(\s*1\s*\)\s+of\s+section\s+26|"
            r"26\s*\(\s*1\s*\)\s+of\s+the\s+act",
            cleaned.lower(),
        ))
        if has_26_1_dg and not has_final_sec:
            return ClassificationResult(
                "CCI", False, None, "procedural_order", 0.96,
                "Section 26(1) prima facie direction to DG for investigation (or dissent thereon); non-final per CCI v. SAIL.",
            )
        if re.search(r"under\s+section\s+33\b|interim\s+(?:relief|order|injunction)", head_up.lower()) and not has_final_sec:
            return ClassificationResult("CCI", True, "interim", None, 0.92, "CCI Section 33 reasoned interim order.")
        return ClassificationResult("CCI", True, "final", None, 0.95, "Substantive CCI antitrust / penalty final order.")

    # Section 31(1) Combination order: distinguish substantive competitive analysis vs routine no-overlap approval
    has_share = bool(re.search(
        r"\[\s*\d+\s*[-–]\s*\d+\s*\]\s*%|market\s+share|\bHHI\b|incremental\s+share|combined\s+share",
        low,
    ))
    has_comp = bool(re.search(
        r"competitor|other\s+(?:key\s+)?players|foreclos|coordinated\s+effects|"
        r"joint\s+control|affirmative\s+voting|veto\s+rights|reserved\s+matters|"
        r"voluntary\s+modifications?|remedies\s+proposed|composite\s+combination|schedule\s+i",
        low,
    ))
    has_segment_governance = bool(re.search(
        r"governance\s+framework|sub-segment|plausible\s+(?:relevant\s+)?market",
        low,
    )) and len(cleaned) >= 7000

    if has_share or has_comp or has_segment_governance:
        return ClassificationResult(
            "CCI", True, "final", None, 0.93,
            "Substantive CCI combination order containing market-share, control, vertical, or structural segment analysis.",
        )

    return ClassificationResult(
        "CCI", False, None, "routine_approval", 0.90,
        "Routine Section 31(1) clearance lacking market-share, competitor, foreclosure, or governance analysis.",
    )


def _classify_rera(cleaned: str) -> ClassificationResult:
    tail = cleaned[-2800:]
    # Strip Adobe digital signature blocks when scanning conclusion
    tail_clean = re.sub(
        r"Digitally\s+signed\s+by[\s\S]*$", "", tail, flags=re.I
    ).strip() or tail
    tlow = tail_clean.lower()

    # Check non-merits exits in operative tail
    is_default = bool(re.search(
        r"dismissed\s+for\s+default|want\s+of\s+prosecution|"
        r"(?:complainant|none)\s+(?:remained|is)\s+absent.*dismissed",
        tlow,
    ))
    if is_default:
        return ClassificationResult("MAHARERA", False, None, "dismissed_for_default", 0.97, "Dismissed for default / non-prosecution.")

    is_settled = bool(re.search(
        r"(?:stands?|is|are|complaint|complaints|matter)\s+(?:hereby\s+)?dispos(?:ed|es)\s+(?:off?\s+)?(?:as\s+(?:amicably\s+)?settled|in\s+view\s+of\s+(?:the\s+)?(?:successful\s+)?conciliation|with\s+consent\s+terms)|"
        r"dispos(?:ed|es)\s+(?:off?\s+)?as\s+settled\s+and\s+withdrawn|"
        r"(?:matter|dispute)\s+(?:is|stands?)\s+(?:amicably\s+)?settled.*consent\s+terms|"
        r"as\s+per\s+(?:the\s+)?(?:conciliation|consent\s+terms).*nothing\s+survives",
        tlow,
    ))
    if is_settled:
        return ClassificationResult("MAHARERA", False, None, "settled", 0.96, "Disposed of as settled / consent terms without merits adjudication.")

    is_withdrawn = bool(re.search(
        r"(?:stands?|is|are|complaint|complaints|matter|applications?)\s+(?:hereby\s+)?dispos(?:ed|es)\s+(?:off?\s+)?as\s+withdrawn|"
        r"dismissed\s+as\s+withdrawn|allowed\s+to\s+(?:be\s+)?withdrawn|"
        r"withdrawn\s+with\s+liberty\s+to\s+file\s+fresh",
        tlow,
    ))
    if is_withdrawn:
        return ClassificationResult("MAHARERA", False, None, "withdrawn", 0.96, "Complaint disposed of as withdrawn.")

    if re.search(r"^\s*INTERIM\s+ORDER\b", cleaned[:2800], re.I | re.M):
        return ClassificationResult("MAHARERA", True, "interim", None, 0.94, "MahaRERA reasoned interim order.")
    if re.search(r"review\s+application", cleaned[:1500], re.I) and "complaint no" not in cleaned[:500].lower():
        return ClassificationResult("MAHARERA", True, "review", None, 0.90, "MahaRERA review order.")

    return ClassificationResult("MAHARERA", True, "final", None, 0.95, "Substantive MahaRERA reasoned final order.")


def _classify_sebi_or_sat(actual_body: str, cleaned: str) -> ClassificationResult:
    head = cleaned[:2200]
    head_up = head.upper()
    tail = cleaned[-3000:].lower()

    if len(cleaned) < 5500 and re.search(
        r"\b(?:ADDENDUM|CORRIGENDUM|ERRATUM|ERRATA)\b", head_up
    ):
        return ClassificationResult(
            actual_body, False, None, "corrigendum", 0.97,
            "Short addendum/corrigendum without standalone merits adjudication.",
        )

    # Abatement on demise / infructuous without merits penalty
    if len(cleaned) < 12000 and re.search(
        r"abate(?:s|d)?\s+(?:on\s+the\s+death|without\s+going\s+into\s+merits)?|"
        r"actio\s+personalis\s+moritur\s+cum\s+persona|"
        r"proceedings?\s+(?:stands?|is|are)\s+(?:abated|infructuous)",
        cleaned.lower(),
    ) and not re.search(r"impos(?:e|ed)\s+a?\s*penalty\s+of\s+rs\.?", tail):
        return ClassificationResult(
            actual_body, False, None, "infructuous", 0.96,
            "Proceedings abated on death of Noticee or disposed as infructuous without merits.",
        )

    if len(cleaned) < 1500 and re.search(r"adjourned|list\s+on", tail):
        return ClassificationResult(actual_body, False, None, "adjournment", 0.90, "Short adjournment notice.")

    title_zone = "\n".join(head.splitlines()[:12]).upper()
    if re.search(r"\b15-?I\s*\(\s*3\s*\)|\brevisional\b|\breview\s+application\b", head, re.I):
        return ClassificationResult(actual_body, True, "review", None, 0.95, f"{actual_body} revisional/review order.")
    if re.search(r"\bINTERIM\s+ORDER\b|\bCONFIRMATORY\s+ORDER\b", title_zone) and "FINAL ORDER" not in title_zone and "ADJUDICATION ORDER" not in title_zone:
        return ClassificationResult(actual_body, True, "interim", None, 0.93, f"{actual_body} interim/confirmatory order.")

    return ClassificationResult(actual_body, True, "final", None, 0.96, f"Substantive {actual_body} final order.")


def _classify_tdsat(cleaned: str) -> ClassificationResult:
    head = cleaned[:2800]
    head_low = head.lower()
    tail_low = cleaned[-2500:].lower()

    # Check page-1 withdrawal first because old PDFs bundle prior interim/notice orders below page 1!
    p1_window = head_low[:1600]
    if re.search(
        r"dismissed\s+as\s+withdrawn|stands?\s+withdrawn|permitted\s+to\s+withdraw|"
        r"settled\s+the\s+matter\s+outside\s+(?:the\s+)?tribunal|settled\s+outside\s+(?:the\s+)?tribunal",
        p1_window,
    ):
        return ClassificationResult("TDSAT", False, None, "withdrawn", 0.96, "Withdrawal / outside-Tribunal settlement order on opening page.")

    if len(cleaned) < 2500 and re.search(r"dismissed\s+for\s+default|want\s+of\s+prosecution", tail_low):
        return ClassificationResult("TDSAT", False, None, "dismissed_for_default", 0.96, "Dismissed for default.")

    if len(cleaned) < 1400 and re.search(r"adjourned\s+to|listed\s+on|re-?notify", tail_low) and not re.search(r"allowed|dismissed", tail_low):
        return ClassificationResult("TDSAT", False, None, "adjournment", 0.92, "Short TDSAT adjournment order.")

    # Check R.A. Review Application
    if re.search(r"\bR\.?\s*A\.?\s*(?:No\.?)?\s*\d+\s*(?:of|/)\s*\d{4}|Review\s+Application", head[:1200], re.I):
        return ClassificationResult("TDSAT", True, "review", None, 0.95, "TDSAT Review Application decision.")

    # Distinguish reasoned interim vs final
    has_final_heading = bool(re.search(r"^\s*JUDG(?:E)?MENT\s*$", head[:1500], re.I | re.M))
    tail_close = cleaned[-1100:].lower()
    has_final_disposal = bool(re.search(
        r"(?:petition|petitions|appeal|appeals|suit)\s+(?:is|are|stands?|therefore,?\s+are)\s+(?:hereby\s+)?(?:allowed|dismissed|partly\s+allowed)|"
        r"impugned\s+(?:demand|demands|order|notice)[^.\n]{0,60}(?:set\s+aside|quashed)|"
        r"decree\s+in\s+(?:favour|terms)|stands?\s+disposed\s+of",
        tail_close,
    ))
    has_interim_ruling = bool(re.search(
        r"pending\s+(?:the\s+)?(?:final\s+)?(?:disposal|adjudication)|"
        r"(?:interim\s+order|interim\s+arrangement)[\s\S]{0,80}(?:made\s+absolute|continu|confirm|modif|recall)|"
        r"modify/recall\s+our\s+order|at\s+this\s+interim\s+stage|survive\s+for\s+trial|"
        r"preliminary\s+issue|not\s+prejudice\s+any\s+of\s+the\s+parties\s+at\s+future\s+stage|"
        r"list\s+for\s+(?:directions|hearing|arguments)\s+on\s+\d",
        tail_close,
    ))

    if has_interim_ruling and not has_final_heading and not has_final_disposal:
        return ClassificationResult("TDSAT", True, "interim", None, 0.92, "TDSAT reasoned interim / preliminary-issue order.")

    return ClassificationResult("TDSAT", True, "final", None, 0.95, "Substantive TDSAT final decision.")


def classify_decision(folder_code: str, rel_path: str, raw_text: str, cleaned_text: str) -> ClassificationResult:
    """Apply hard script/empty filters and per-tribunal load/drop classification."""
    fc = (folder_code or "").lower().strip()
    actual_body = detect_actual_body(fc, cleaned_text)

    if not cleaned_text or len(cleaned_text.strip()) < 250:
        return ClassificationResult(actual_body, False, None, "empty_or_illegible", 0.99, "Empty or <250 char text after cleaning.")

    deva = len(_RE_DEVA.findall(cleaned_text))
    ascii_cnt = len(_RE_ALPHA.findall(cleaned_text))
    if ascii_cnt < 150 or (deva / max(1, deva + ascii_cnt)) > 0.30:
        return ClassificationResult(actual_body, False, None, "non_english", 0.98, f"Predominantly non-English text (ascii={ascii_cnt}, deva={deva}).")

    if fc == "atfp":
        return _classify_atfp(rel_path, cleaned_text)
    if fc == "cci":
        return _classify_cci(rel_path, cleaned_text)
    if fc == "rera":
        return _classify_rera(cleaned_text)
    if fc in ("sat", "sebi"):
        return _classify_sebi_or_sat(actual_body, cleaned_text)
    if fc == "tdsat":
        return _classify_tdsat(cleaned_text)

    return ClassificationResult(actual_body, True, "final", None, 0.70, f"Default load for unknown body {fc}.")
