"""Database-backed statutory and case-law authority verification & provenance checks."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .tools import LookupTracker

_BARE_CASE_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9.&'\-]+(?:\s+[A-Z][A-Za-z0-9.&'\-]+){0,5})\s+(?:v\.|vs\.?)\s+"
    r"([A-Z][A-Za-z0-9.&'\-]+(?:\s+[A-Z][A-Za-z0-9.&'\-]+){0,5})"
)
_REPORTER_RE = re.compile(
    r"\(\d{4}\)\s+\d+\s+SCC\s+\d+|\[\d{4}\]\s+\d+\s+SCR\s+\d+|\d{4}\s+INSC\s+\d+|"
    r"AIR\s+\d{4}\s+(?:SC|Bom|Del|Mad|Cal|Kar|All|AP|Ker)\s+\d+"
)
_CITE_TAG_RE = re.compile(r"\[(?:cite|sec):([A-Za-z0-9_-]+)\]")
_SUBSTANTIVE_LAW_RE = re.compile(
    r"\b(?:Section|Sec\.|s\.|Article|Art\.|Order\s+[IVX]+|Rule\s+\d+|"
    r"Income-tax\s+Act|Limitation\s+Act|BNS|BNSS|BSA|CPC|CrPC|IPC|NI\s+Act|"
    r"POCSO|Registration\s+Act|Transfer\s+of\s+Property\s+Act|HMA|"
    r"Arbitration\s+Act|CGST|Companies\s+Act|Social\s+Security\s+Code|OSH\s+Code)\b",
    re.IGNORECASE,
)

# Statuses considered safe to rely on as authoritative statutory grounding.
VERIFIED_AUTHORITY_STATUSES = {"verified", "exact_match"}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalize_sec_num(val: str) -> str:
    """Normalize section/article identifier for exact section number comparison."""
    s = re.sub(r"^(?:section|sec\.?|article|art\.?|order)\s+", "", str(val or "").strip(), flags=re.I)
    # Strip subsection suffix "(1)(a)" ONLY when comparing base section match if needed
    return s.strip().lower()


def _base_section_num(val: str) -> str:
    s = _normalize_sec_num(val)
    m = re.match(r"^([0-9]+[a-z]?|[ivxlcdm]+)", s, re.I)
    return m.group(1).lower() if m else s


def _extract_year(act_name: str) -> Optional[int]:
    m = re.search(r"\b(18\d{2}|19\d{2}|20\d{2})\b", act_name or "")
    return int(m.group(1)) if m else None


@dataclass
class VerifiedSection:
    """Result of verifying a statutory rule against the lookups database."""

    handle: Optional[str]
    act: str
    section: str
    unit: str
    title: str
    text: str
    # Verification statuses:
    # "verified" | "partial_match" | "conflicting_text" | "superseded_version"
    # | "wrong_section" | "search_snippet_only" | "unavailable" | "unresolved"
    verification_status: str
    binding_level: str = "statutory_primary"
    matched_keywords: Tuple[str, ...] = ()
    missing_keywords: Tuple[str, ...] = ()
    contradicting_phrases: Tuple[str, ...] = ()
    source_id: Optional[str] = None
    retrieved_at: str = ""
    statutory_version: str = ""
    matched_excerpt: str = ""
    is_authoritative: bool = False


class AuthorityResolver:
    """Grounded verifier for statutes, sections, articles, and precedents via LookupTracker."""

    def __init__(self, tracker: Optional[LookupTracker] = None) -> None:
        self.tracker = tracker
        self._section_cache: Dict[Tuple[str, str, str, tuple, tuple, Optional[int]], VerifiedSection] = {}

    def verify_section(
        self,
        act: str,
        section: str,
        unit: str = "section",
        expected_keywords: Sequence[str] = (),
        effective_year_hint: Optional[int] = None,
        forbidden_contradictions: Sequence[str] = (),
        allow_search_fallback: bool = False,
    ) -> VerifiedSection:
        """Fetch full bare-act text via lookups and perform strict provenance verification.

        Rules enforced:
        - Requires ALL `expected_keywords` to match in the full bare-act text for `verified`.
        - Partial keyword hits yield `partial_match` (`is_authoritative=False`) and MUST NOT
          promote to `verified`.
        - Detects wrong returned section number (`wrong_section`), superseded/mismatched statutory
          year (`superseded_version`), and explicit contradicting wording (`conflicting_text`).
        - Never treats search snippets (`search_statutes`) as authoritative statutory text.
        """
        normalized_act = act.strip()
        if (
            normalized_act.lower() in {"income-tax act", "income tax act"}
            and effective_year_hint is not None
            and effective_year_hint < 2026
        ):
            normalized_act = "Income-tax Act, 1961"

        key = (
            normalized_act.lower(),
            section.strip().lower(),
            unit.strip().lower(),
            tuple(expected_keywords),
            tuple(forbidden_contradictions),
            effective_year_hint,
        )
        if key in self._section_cache:
            return self._section_cache[key]

        ts = _utc_now_iso()
        if self.tracker is None or getattr(self.tracker, "_lookups", None) is None:
            unresolved = VerifiedSection(
                handle=None,
                act=normalized_act,
                section=section,
                unit=unit,
                title="",
                text="",
                verification_status="unavailable",
                missing_keywords=tuple(expected_keywords),
                retrieved_at=ts,
                is_authoritative=False,
            )
            self._section_cache[key] = unresolved
            return unresolved

        raw_res = self.tracker._lookups.get_section(normalized_act, section, unit=unit)
        if not raw_res or not raw_res.get("handle"):
            if allow_search_fallback and hasattr(self.tracker._lookups, "search_statutes"):
                snippets = self.tracker._lookups.search_statutes(f"{normalized_act} {section}", limit=3)
                if snippets:
                    self.tracker._record(snippets)
                    first_s = snippets[0] if isinstance(snippets, list) else {}
                    snip_only = VerifiedSection(
                        handle=first_s.get("handle"),
                        act=first_s.get("act") or normalized_act,
                        section=str(first_s.get("section") or section),
                        unit=str(first_s.get("unit") or unit),
                        title=first_s.get("title") or "",
                        text=first_s.get("snippet") or "",
                        verification_status="search_snippet_only",
                        missing_keywords=tuple(expected_keywords),
                        source_id=first_s.get("handle"),
                        retrieved_at=ts,
                        is_authoritative=False,
                    )
                    self._section_cache[key] = snip_only
                    return snip_only

            unavail = VerifiedSection(
                handle=None,
                act=normalized_act,
                section=section,
                unit=unit,
                title="",
                text="",
                verification_status="unavailable",
                missing_keywords=tuple(expected_keywords),
                retrieved_at=ts,
                is_authoritative=False,
            )
            self._section_cache[key] = unavail
            return unavail

        # Check if lookup returned snippet-only payload without actual statutory text.
        text = str(raw_res.get("text") or "")
        if not text.strip():
            snip_only = VerifiedSection(
                handle=raw_res.get("handle"),
                act=raw_res.get("act") or normalized_act,
                section=str(raw_res.get("section") or section),
                unit=str(raw_res.get("unit") or unit),
                title=str(raw_res.get("title") or ""),
                text=str(raw_res.get("snippet") or ""),
                verification_status="search_snippet_only" if raw_res.get("snippet") else "unavailable",
                missing_keywords=tuple(expected_keywords),
                source_id=raw_res.get("handle"),
                retrieved_at=ts,
                is_authoritative=False,
            )
            self._section_cache[key] = snip_only
            return snip_only

        # Verify statutory identity before recording handle as valid authority.
        returned_act = str(raw_res.get("act") or normalized_act)
        returned_sec = str(raw_res.get("section") or section)
        req_year = _extract_year(normalized_act)
        ret_year = _extract_year(returned_act)
        if req_year is not None and ret_year is not None and req_year != ret_year:
            sup = VerifiedSection(
                handle=raw_res.get("handle"),
                act=returned_act,
                section=returned_sec,
                unit=str(raw_res.get("unit") or unit),
                title=str(raw_res.get("title") or ""),
                text=text,
                verification_status="superseded_version",
                missing_keywords=tuple(expected_keywords),
                source_id=raw_res.get("handle"),
                retrieved_at=ts,
                statutory_version=str(ret_year),
                is_authoritative=False,
            )
            self._section_cache[key] = sup
            return sup

        if (
            effective_year_hint is not None
            and "income-tax act" in returned_act.lower()
            and effective_year_hint < 2026
            and ret_year == 2025
        ):
            sup = VerifiedSection(
                handle=raw_res.get("handle"),
                act=returned_act,
                section=returned_sec,
                unit=str(raw_res.get("unit") or unit),
                title=str(raw_res.get("title") or ""),
                text=text,
                verification_status="superseded_version",
                missing_keywords=tuple(expected_keywords),
                source_id=raw_res.get("handle"),
                retrieved_at=ts,
                statutory_version=str(ret_year),
                is_authoritative=False,
            )
            self._section_cache[key] = sup
            return sup

        if _base_section_num(returned_sec) != _base_section_num(section):
            wrong_sec = VerifiedSection(
                handle=raw_res.get("handle"),
                act=returned_act,
                section=returned_sec,
                unit=str(raw_res.get("unit") or unit),
                title=str(raw_res.get("title") or ""),
                text=text,
                verification_status="wrong_section",
                missing_keywords=tuple(expected_keywords),
                source_id=raw_res.get("handle"),
                retrieved_at=ts,
                is_authoritative=False,
            )
            self._section_cache[key] = wrong_sec
            return wrong_sec

        # Record valid bare-act retrieval in LookupTracker.
        cache_args = {"act": normalized_act, "section": section, "unit": unit}
        self.tracker._record(raw_res)
        self.tracker._cache[("get_section", str(sorted(cache_args.items())))] = raw_res

        title = str(raw_res.get("title") or "")
        hay = (title + "\n" + text).lower()

        contradicting = tuple(fc for fc in forbidden_contradictions if fc.lower() in hay)
        matched = tuple(kw for kw in expected_keywords if kw.lower() in hay)
        missing = tuple(kw for kw in expected_keywords if kw.lower() not in hay)

        if contradicting:
            status = "conflicting_text"
            is_auth = False
        elif expected_keywords and missing:
            status = "partial_match"
            is_auth = False
        else:
            status = "verified"
            is_auth = True

        # Extract short version/effective-date note & matched excerpt for auditability.
        ver_match = re.search(
            r"(?:w\.e\.f\.?\s*[0-9]{1,2}[-./][0-9]{1,2}[-./][0-9]{2,4}|Act\s+No\.?\s*\d+\s+of\s+\d{4}(?:,\s*w\.e\.f\.?\s*[0-9.-]+)?|effective\s+from\s+[^\n.]+)",
            text,
            re.I,
        )
        stat_ver = (
            ver_match.group(0).strip()
            if ver_match
            else (str(ret_year) if ret_year else str(returned_act))
        )
        excerpt = ""
        if matched:
            idx = hay.find(matched[0].lower())
            if idx != -1:
                full_str = title + "\n" + text
                excerpt = re.sub(r"\s+", " ", full_str[max(0, idx - 50) : idx + 150]).strip()
        if not excerpt:
            excerpt = re.sub(r"\s+", " ", text[:180]).strip()

        verified = VerifiedSection(
            handle=raw_res["handle"],
            act=returned_act,
            section=returned_sec,
            unit=str(raw_res.get("unit") or unit),
            title=title,
            text=text,
            verification_status=status,
            binding_level="statutory_primary",
            matched_keywords=matched,
            missing_keywords=missing,
            contradicting_phrases=contradicting,
            source_id=f"{raw_res['handle']} ({returned_act} {unit} {returned_sec})",
            retrieved_at=ts,
            statutory_version=stat_ver,
            matched_excerpt=excerpt,
            is_authoritative=is_auth,
        )
        self._section_cache[key] = verified
        return verified

    def search_supporting_judgment(
        self,
        query: str,
        court: Optional[str] = None,
        limit: int = 3,
    ) -> Optional[Dict[str, Any]]:
        """Query judgment lookup safely and retrieve full text before accepting."""
        if self.tracker is None or getattr(self.tracker, "_lookups", None) is None:
            return None
        hits = self.tracker._lookups.search_judgments(query, court=court, limit=limit)
        if not hits:
            return None
        self.tracker._record(hits)
        first = hits[0] if isinstance(hits, list) else None
        if first and first.get("handle"):
            full = self.tracker._lookups.get_judgment(first["handle"])
            if full and (full.get("text") or "").strip():
                self.tracker._record(full)
                return full
        # Do NOT return search snippet alone as verified judgment text.
        return None

    @property
    def handles_seen(self) -> Set[str]:
        if self.tracker is None:
            return set()
        return set(self.tracker.handles_seen)


def sanitize_citation_prose(
    text: str,
    valid_handles: Set[str],
    authoritative_handle_by_name: Optional[Dict[str, str]] = None,
) -> str:
    """Enforce strict handle provenance on prose (no invented handles or untagged citations)."""
    if not text:
        return text

    def _check_tag(m: re.Match[str]) -> str:
        handle = m.group(1)
        if handle in valid_handles:
            return m.group(0)
        return f"[unverified: {handle}]"

    out = _CITE_TAG_RE.sub(_check_tag, text)

    def _tag_case_match(m: re.Match[str]) -> str:
        tail = out[m.end() : m.end() + 160].split("\n", 1)[0]
        if "[cite:" in tail or "[sec:" in tail or "[unverified:" in tail:
            return m.group(0)
        if authoritative_handle_by_name:
            name_low = m.group(0).lower()
            for cand_name, h in authoritative_handle_by_name.items():
                if cand_name in name_low and h in valid_handles:
                    return f"{m.group(0)} [cite:{h}]"
        return f"{m.group(0)} [unverified: {m.group(0)}]"

    pieces: List[str] = []
    pos = 0
    for m in _BARE_CASE_RE.finditer(out):
        if m.start() < pos:
            continue
        pieces.append(out[pos : m.start()])
        pieces.append(_tag_case_match(m))
        pos = m.end()
    pieces.append(out[pos:])
    out = "".join(pieces)

    pieces = []
    pos = 0
    for m in _REPORTER_RE.finditer(out):
        if m.start() < pos:
            continue
        tail = out[m.end() : m.end() + 160].split("\n", 1)[0]
        pieces.append(out[pos : m.start()])
        if "[cite:" in tail or "[sec:" in tail or "[unverified:" in tail:
            pieces.append(m.group(0))
        else:
            pieces.append(f"{m.group(0)} [unverified: {m.group(0)}]")
        pos = m.end()
    pieces.append(out[pos:])
    return "".join(pieces)


def assert_finding_provenance(
    finding: Dict[str, Any],
    valid_handles: Set[str],
) -> Dict[str, Any]:
    """Validate and clean finding authorities; prevent unverified assertions of statutory/case tags."""
    out = dict(finding)
    raw_auths = out.get("authorities") or []
    cleaned_auths: List[Dict[str, str]] = []
    seen_handles: Set[str] = set()

    for auth in raw_auths:
        if not isinstance(auth, dict):
            continue
        handle = str(auth.get("handle") or "").strip()
        use = str(auth.get("use") or "").strip()
        if handle and handle in valid_handles and handle not in seen_handles:
            seen_handles.add(handle)
            cleaned_auths.append({"handle": handle, "use": use})

    out["authorities"] = cleaned_auths

    for fld in ("problem", "why_it_matters", "fix"):
        if isinstance(out.get(fld), str):
            out[fld] = sanitize_citation_prose(out[fld], valid_handles)

    body = f"{out.get('problem', '')} {out.get('why_it_matters', '')}"
    if _SUBSTANTIVE_LAW_RE.search(body) and not cleaned_auths and "[unverified:" not in body:
        if out.get("_verification_status") in ("unresolved", "partial_match", "unavailable", "search_snippet_only"):
            out["why_it_matters"] = (
                f"{out['why_it_matters']} [unverified: statutory authority not fully verified]"
            ).strip()

    return out


def ensure_verified_list(handles: Iterable[str], valid_handles: Set[str]) -> List[str]:
    """Return sorted deduplicated subset of handles that are actually verified in handles_seen."""
    return sorted({h for h in handles if h in valid_handles})
