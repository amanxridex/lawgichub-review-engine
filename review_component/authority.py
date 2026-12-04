"""Database-backed statutory and case-law authority resolution & provenance checks."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .tools import LookupTracker

# Matches bare case names matching trial_kit/validate.py's rule.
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


@dataclass
class VerifiedSection:
    """Result of verifying a statutory rule against the lookups database."""

    handle: Optional[str]
    act: str
    section: str
    unit: str
    title: str
    text: str
    verification_status: str  # "verified" | "partial_match" | "unresolved"
    binding_level: str = "statutory_primary"
    matched_keywords: Tuple[str, ...] = ()


class AuthorityResolver:
    """Grounded verifier for statutes, sections, articles, and precedents via LookupTracker."""

    def __init__(self, tracker: Optional[LookupTracker] = None) -> None:
        self.tracker = tracker
        self._section_cache: Dict[Tuple[str, str, str], VerifiedSection] = {}

    def verify_section(
        self,
        act: str,
        section: str,
        unit: str = "section",
        expected_keywords: Sequence[str] = (),
        effective_year_hint: Optional[int] = None,
    ) -> VerifiedSection:
        """Fetch a bare-act section via lookups and check keyword provenance."""
        normalized_act = act.strip()
        # Disambiguate Income-tax Act 1961 vs 2025 explicitly when tax-year requires 1961.
        if (
            normalized_act.lower() in {"income-tax act", "income tax act"}
            and effective_year_hint is not None
            and effective_year_hint < 2026
        ):
            normalized_act = "Income-tax Act, 1961"

        key = (normalized_act.lower(), section.strip().lower(), unit.strip().lower())
        if key in self._section_cache:
            return self._section_cache[key]

        if self.tracker is None or getattr(self.tracker, "_lookups", None) is None:
            unresolved = VerifiedSection(
                handle=None,
                act=normalized_act,
                section=section,
                unit=unit,
                title="",
                text="",
                verification_status="unresolved",
            )
            self._section_cache[key] = unresolved
            return unresolved

        cache_args = {"act": normalized_act, "section": section, "unit": unit}
        raw_res = self.tracker._lookups.get_section(normalized_act, section, unit=unit)
        if raw_res and raw_res.get("handle"):
            self.tracker._record(raw_res)
            self.tracker._cache[("get_section", str(sorted(cache_args.items())))] = raw_res

        if not raw_res or not raw_res.get("handle"):
            unresolved = VerifiedSection(
                handle=None,
                act=normalized_act,
                section=section,
                unit=unit,
                title="",
                text="",
                verification_status="unresolved",
            )
            self._section_cache[key] = unresolved
            return unresolved

        text = raw_res.get("text") or ""
        title = raw_res.get("title") or ""
        hay = (title + "\n" + text).lower()
        matched = tuple(kw for kw in expected_keywords if kw.lower() in hay)
        if not expected_keywords or len(matched) == len(expected_keywords) or (
            len(expected_keywords) >= 2 and len(matched) >= 1
        ):
            status = "verified"
        else:
            status = "partial_match"

        verified = VerifiedSection(
            handle=raw_res["handle"],
            act=raw_res.get("act") or normalized_act,
            section=str(raw_res.get("section") or section),
            unit=str(raw_res.get("unit") or unit),
            title=title,
            text=text,
            verification_status=status,
            binding_level="statutory_primary",
            matched_keywords=matched,
        )
        self._section_cache[key] = verified
        return verified

    def search_supporting_judgment(
        self,
        query: str,
        court: Optional[str] = None,
        limit: int = 3,
    ) -> Optional[Dict[str, Any]]:
        """Query judgment lookup safely and record handle if found."""
        if self.tracker is None or getattr(self.tracker, "_lookups", None) is None:
            return None
        hits = self.tracker._lookups.search_judgments(query, court=court, limit=limit)
        if not hits:
            return None
        self.tracker._record(hits)
        first = hits[0] if isinstance(hits, list) else None
        if first and first.get("handle"):
            full = self.tracker._lookups.get_judgment(first["handle"])
            if full:
                self.tracker._record(full)
                return full
        return first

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

    # 1. Replace any [cite:H] / [sec:H] whose handle was not fetched with [unverified: H].
    def _check_tag(m: re.Match[str]) -> str:
        handle = m.group(1)
        if handle in valid_handles:
            return m.group(0)
        return f"[unverified: {handle}]"

    out = _CITE_TAG_RE.sub(_check_tag, text)

    # 2. Ensure every bare `Party A v. Party B` has a verified tag or [unverified: ...] within 160 chars.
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

    # Run backward replacements safely via regex rebuild loop.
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

    # 3. Tag bare reporter citations cleanly as well.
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

    # Sanitize prose fields to prevent dangling invalid handles or untagged case names.
    for fld in ("problem", "why_it_matters", "fix"):
        if isinstance(out.get(fld), str):
            out[fld] = sanitize_citation_prose(out[fld], valid_handles)

    # Mark unverified if substantive statutory/case law is claimed without any verified handle.
    body = f"{out.get('problem', '')} {out.get('why_it_matters', '')}"
    if _SUBSTANTIVE_LAW_RE.search(body) and not cleaned_auths and "[unverified:" not in body:
        # Leave fact-only or minor drafting findings clean, but disclose unverified law cleanly if needed.
        if out.get("_source") == "deterministic" and out.get("_verification_status") == "unresolved":
            out["why_it_matters"] = (
                f"{out['why_it_matters']} [unverified: statutory text unavailable in offline lookup]"
            ).strip()

    return out


def ensure_verified_list(handles: Iterable[str], valid_handles: Set[str]) -> List[str]:
    """Return sorted deduplicated subset of handles that are actually verified in handles_seen."""
    return sorted({h for h in handles if h in valid_handles})
