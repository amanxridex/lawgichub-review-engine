"""Fast cached verbatim quote, page indexing, and value-quote verification helpers for Part 1."""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Optional, Tuple

from .normalise import MONTH_MAP, _DEV_DIGITS, _PUNCT, flat_text, squash_text

_PAGE_HEADER_RE = re.compile(r"^=== Page (\d+)(?::([^\n]*))? ===$", re.M)


def split_file_pages(text: str) -> Tuple[Dict[int, str], List[int]]:
    """Parse `=== Page N ===` markers into ({page_num: body}, unreadable_page_nums)."""
    heads = list(_PAGE_HEADER_RE.finditer(text or ""))
    if not heads:
        return {}, []
    pages: Dict[int, str] = {}
    unreadable: List[int] = []
    for i, m in enumerate(heads):
        pnum = int(m.group(1))
        hdr_note = (m.group(2) or "").strip()
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[m.end():end]
        pages[pnum] = body
        if "NOT READ" in hdr_note.upper() or (not body.strip()):
            unreadable.append(pnum)
    return pages, sorted(set(unreadable))


def quote_in(text: str, quote: str) -> bool:
    q = squash_text(quote)
    return bool(q) and q in squash_text(text)


def value_in_quote(value: str, quote: str) -> bool:
    v = squash_text(value)
    return bool(v) and v in squash_text(quote)


def words_cover(key_s: str, got_s: str) -> float:
    stop = {
        "the", "a", "an", "of", "and", "or", "to", "in", "on", "at", "by", "for", "with", "from", "as",
        "is", "was", "be", "no", "nos", "s", "r", "v", "vs", "versus", "shri", "smt", "sri", "mr",
        "mrs", "ms", "dr", "late", "through", "its", "his", "her", "their", "this", "that", "which", "who",
    }
    kw = {w for w in re.findall(r"[a-z0-9\u0900-\u0d7f]+", flat_text(key_s)) if len(w) > 1 and w not in stop}
    if not kw:
        return 0.0
    gw = {w for w in re.findall(r"[a-z0-9\u0900-\u0d7f]+", flat_text(got_s)) if len(w) > 1 and w not in stop}
    return len(kw & gw) / len(kw)


def build_squashed_orig_map(text: str) -> Tuple[str, List[int]]:
    """Fast squashed text + origin index map computed once per page/doc."""
    if text.isascii():
        # Fast ASCII path (no per-char unicodedata calls!)
        low = text.translate(_PUNCT).lower()
        chars = []
        omap = []
        for idx, ch in enumerate(low):
            if not ch.isspace():
                chars.append(ch)
                omap.append(idx)
        return "".join(chars), omap
    # Unicode / Devanagari path preserving 1-to-1 NFC length per slice cleanly
    chars = []
    omap = []
    for idx, ch in enumerate(text):
        nrm = unicodedata.normalize("NFC", ch).translate(_PUNCT).translate(_DEV_DIGITS).lower()
        for sub_ch in nrm:
            if not sub_ch.isspace():
                chars.append(sub_ch)
                omap.append(idx)
    return "".join(chars), omap


def _extract_verbatim_sub(quote: str, value: str) -> Optional[str]:
    sq_q, omap = build_squashed_orig_map(quote)
    sq_v = squash_text(value)
    p = sq_q.find(sq_v)
    if p == -1 or not sq_v:
        return None
    a = omap[p]
    b = omap[min(len(omap) - 1, p + len(sq_v) - 1)] + 1
    sub = quote[a:b]
    return sub if sub.strip() else None


class FastTextVerifier:
    """Per-file cached index for O(1) page checks and O(m) verbatim quote localization."""

    def __init__(self, text: str, pages_map: Dict[int, str]) -> None:
        self.text = text
        self.pages_map = pages_map
        self.has_pages = bool(pages_map)
        self.squashed_pages: Dict[int, str] = {p: squash_text(b) for p, b in pages_map.items()}
        self._squashed_full: Optional[str] = None
        self._map_cache: Dict[int, Tuple[str, List[int]]] = {}

    @property
    def squashed_full(self) -> str:
        if self._squashed_full is None:
            self._squashed_full = squash_text(self.text)
        return self._squashed_full

    def quote_in_full(self, quote: str) -> bool:
        q = squash_text(quote)
        if not q:
            return False
        if self.has_pages:
            return any(q in sq for sq in self.squashed_pages.values()) or (q in self.squashed_full)
        return q in self.squashed_full

    def pages_of_quote(self, quote: str) -> List[int]:
        q = squash_text(quote)
        if not q:
            return []
        return [p for p, sq in self.squashed_pages.items() if q in sq]

    def get_sq_map(self, page_key: int) -> Tuple[str, List[int]]:
        if page_key not in self._map_cache:
            tgt = self.pages_map[page_key] if page_key in self.pages_map else self.text
            self._map_cache[page_key] = build_squashed_orig_map(tgt)
        return self._map_cache[page_key]

    def locate_on(self, page_key: int, value: str, approx_quote: str) -> Optional[Tuple[str, str]]:
        tgt = self.pages_map[page_key] if page_key in self.pages_map else self.text
        if not tgt or not value or not value.strip():
            return None
        sq_text, orig_map = self.get_sq_map(page_key)
        if not sq_text:
            return None
        sq_val = squash_text(value)
        if not sq_val or sq_val not in sq_text:
            return None

        sq_q = squash_text(approx_quote or "")
        if sq_q and sq_val in sq_q:
            pos = sq_text.find(sq_q)
            if pos != -1:
                end_pos = min(len(orig_map) - 1, pos + len(sq_q) - 1)
                raw_a, raw_b = orig_map[pos], orig_map[end_pos] + 1
                raw_q = tgt[raw_a:raw_b].strip()
                if 4 <= len(raw_q) <= 300:
                    v_sub = _extract_verbatim_sub(raw_q, value)
                    if v_sub:
                        return v_sub, raw_q

        v_pos = sq_text.find(sq_val)
        if v_pos == -1:
            return None
        v_orig_a = orig_map[v_pos]
        v_orig_b = orig_map[min(len(orig_map) - 1, v_pos + len(sq_val) - 1)] + 1
        verbatim_val = tgt[v_orig_a:v_orig_b]
        left = max(0, v_orig_a - 100)
        right = min(len(tgt), v_orig_b + 120)
        for nl in ("\n", ". "):
            nl_idx = tgt.rfind(nl, left, v_orig_a)
            if nl_idx != -1:
                left = nl_idx + len(nl)
                break
        nl_r = tgt.find("\n", v_orig_b, right)
        if nl_r != -1:
            right = nl_r
        cand_q = tgt[left:right].strip()
        if len(cand_q) < 4:
            cand_q = tgt[max(0, v_orig_a - 40) : min(len(tgt), v_orig_b + 40)].strip()
        if len(cand_q) > 290:
            cand_q = tgt[max(0, v_orig_a - 80) : min(len(tgt), v_orig_b + 160)].strip()[:290]
        if 4 <= len(cand_q) <= 300 and value_in_quote(verbatim_val, cand_q):
            return verbatim_val, cand_q
        return None

    def candidate_tight_pairs(
        self,
        page_key: int,
        ver_val: str,
        ver_q: str,
        kind: str,
    ) -> List[Tuple[str, str]]:
        """Yield tighter verbatim (value, quote) windows excluding nearby numeric/date distractors."""
        tgt = self.pages_map[page_key] if page_key in self.pages_map else self.text
        if not tgt or not ver_val:
            return []
        sq_text, orig_map = self.get_sq_map(page_key)
        sq_v = squash_text(ver_val)
        sq_q = squash_text(ver_q)
        if not sq_v or not sq_text:
            return []

        # Anchor inside the matched ver_q span first so we repair the exact occurrence.
        v_pos = -1
        if sq_q and sq_v in sq_q:
            q_pos = sq_text.find(sq_q)
            if q_pos != -1:
                rel = sq_q.find(sq_v)
                if rel != -1:
                    v_pos = q_pos + rel
        if v_pos == -1:
            v_pos = sq_text.find(sq_v)
        if v_pos == -1:
            return []

        va = orig_map[v_pos]
        vb = orig_map[min(len(orig_map) - 1, v_pos + len(sq_v) - 1)] + 1
        exact_v = tgt[va:vb].strip()

        def _word_left(start_limit: int) -> int:
            idx = max(0, start_limit)
            while idx < va and idx > 0 and not tgt[idx - 1].isspace():
                idx += 1
            return idx

        def _word_right(end_limit: int) -> int:
            idx = min(len(tgt), end_limit)
            while idx > vb and idx < len(tgt) and not tgt[idx].isspace():
                idx -= 1
            return idx

        lefts: List[int] = []
        clause_start = max(0, va - 55)
        for sep in ("\n", ". ", "; ", ", ", "("):
            sidx = tgt.rfind(sep, clause_start, va)
            if sidx != -1:
                clause_start = max(clause_start, sidx + len(sep))
        for cand_l in (clause_start, _word_left(va - 35), _word_left(va - 15), va):
            while cand_l < va and tgt[cand_l].isspace():
                cand_l += 1
            if cand_l not in lefts and cand_l <= va:
                lefts.append(cand_l)

        rights: List[int] = [vb]
        clause_end = min(len(tgt), vb + 45)
        for sep in ("\n", ".", ";", ",", ")"):
            sidx = tgt.find(sep, vb, clause_end)
            if sidx != -1:
                clause_end = min(clause_end, sidx)
        for cand_r in (clause_end, _word_right(vb + 20)):
            while cand_r > vb and tgt[cand_r - 1].isspace():
                cand_r -= 1
            if cand_r not in rights and cand_r >= vb:
                rights.append(cand_r)

        cands: List[Tuple[str, str]] = []
        seen_q: set[str] = set()
        # Prefix windows ending at vb (cuts trailing account numbers / years / adjacent codes)
        for l_idx in lefts:
            q_s = tgt[l_idx:vb].strip()
            if 4 <= len(q_s) <= 300 and q_s not in seen_q:
                seen_q.add(q_s)
                cands.append((exact_v, q_s))
        # Suffix windows starting at va (cuts leading distractor numbers)
        for r_idx in rights:
            q_s = tgt[va:r_idx].strip()
            if 4 <= len(q_s) <= 300 and q_s not in seen_q:
                seen_q.add(q_s)
                cands.append((exact_v, q_s))

        # For malformed/OCR digit amounts accompanied by adjacent Indian word-amounts, offer the word phrase.
        if kind == "amount":
            tail = tgt[vb : min(len(tgt), vb + 100)]
            wm = re.search(
                r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
                r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
                r"eighty|ninety|hundred|thousand|lakh|lakhs|lac|lacs|crore|crores)"
                r"[a-zA-Z\s\-]{0,75}?(?:\bonly\b|\brupees\b|\blakhs?\b|\blacs?\b|\bcrores?\b)",
                tail,
                re.I,
            )
            if wm:
                wphrase = re.sub(r"\s+", " ", wm.group(0)).strip(" ,.;:()")
                raw_w = wm.group(0).strip(" ,.;:()")
                if 4 <= len(raw_w) <= 300 and raw_w not in seen_q:
                    seen_q.add(raw_w)
                    cands.append((raw_w, raw_w))

        return cands


def quote_dates_set(text: str) -> set[str]:
    """Mirror trial_kit.values.dates (plus Devanagari digits) for strict _value_wrong prevention."""
    t = flat_text(text)
    out: set[str] = set()
    for d, m, y in re.findall(r"(?<!\d)(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*((?:19|20)\d{2}|\d{2})(?!\d)", t):
        yi = int(y) if len(y) == 4 else (2000 + int(y) if int(y) < 50 else 1900 + int(y))
        for dd, mm in ((int(d), int(m)), (int(m), int(d))):
            if 1 <= dd <= 31 and 1 <= mm <= 12:
                out.add(f"{yi:04d}-{mm:02d}-{dd:02d}")
    for d, mn, y in re.findall(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s*(?:day\s+of\s+)?([a-z]{3,9})[,.]?\s*((?:19|20)\d{2})(?!\d)", t):
        if MONTH_MAP.get(mn) and 1 <= int(d) <= 31:
            out.add(f"{int(y):04d}-{MONTH_MAP[mn]:02d}-{int(d):02d}")
    for mn, d, y in re.findall(r"\b([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*((?:19|20)\d{2})(?!\d)", t):
        if MONTH_MAP.get(mn) and 1 <= int(d) <= 31:
            out.add(f"{int(y):04d}-{MONTH_MAP[mn]:02d}-{int(d):02d}")
    for y, m, d in re.findall(r"(?<!\d)((?:19|20)\d{2})-(\d{2})-(\d{2})(?!\d)", t):
        out.add(f"{y}-{m}-{d}")
    return out


def quote_amounts_set(text: str) -> set[int]:
    """Mirror trial_kit.values.amounts for strict _value_wrong prevention."""
    t = flat_text(text)
    out: set[int] = set()
    amt_re = re.compile(
        r"(?:rs\.?|inr|₹|रु\.?|रुपये)\s*/?-?\s*(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr\.?)?"
        r"|(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?)",
        re.I,
    )
    for a, u1, b, u2 in amt_re.findall(t):
        n, u = (a, u1) if a else (b, u2)
        try:
            v = float(n.replace(",", ""))
        except ValueError:
            continue
        ul = (u or "").lower()
        if ul.startswith(("lakh", "lac")):
            v *= 1e5
        elif ul.startswith(("crore", "cr")):
            v *= 1e7
        out.add(int(round(v)))
    for n in re.findall(r"(?<![\d.])(\d{1,3}(?:,\d{2})*,\d{3}|\d{4,})(?:\.\d+)?(?![\d])", t):
        out.add(int(n.replace(",", "")))
    return out
