"""Part 2: 100% Deterministic Draft Check (Pure Python stdlib, ZERO AI/LLM calls)."""
from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .normalise import (
    Mention,
    context_tokens,
    cross_script_phonetic_key,
    devanagari_digits,
    expand_org_abbrevs,
    extract_mentions,
    extract_party_tokens,
    flat_text,
    law_canonical_key,
    number_core_key,
    phonetic_name_key,
    split_lines_with_spans,
    squash_text,
    transliterate_devanagari,
)

COMPARABLE_KINDS = {"event", "deadline", "amount", "number", "law", "party"}


def _flatten_sheet_facts(sheets: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for sh in sheets or []:
        if not isinstance(sh, dict):
            continue
        fid_file = str(sh.get("file_id") or "")
        for f in sh.get("facts") or []:
            if isinstance(f, dict):
                items.append({"file_id": fid_file, "fact": f})
    return items


def _fact_canonical_targets(fact: Dict[str, Any]) -> Tuple[str, str]:
    kind = str(fact.get("kind") or "")
    raw_norm = str(fact.get("normalised") or fact.get("value") or "").strip()
    if kind in ("event", "deadline"):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{4}-\d{2}|\d{4}", raw_norm):
            return kind, raw_norm
        # Period deadline e.g. "15 days"
        per = extract_mentions(raw_norm)
        for m in per:
            if m.kind == "deadline":
                return "deadline", m.normalised
        return kind, flat_text(raw_norm)
    if kind == "amount":
        return "amount", _clean_amount_key(raw_norm)
    if kind == "law":
        return "law", law_canonical_key(raw_norm)
    if kind == "number":
        return "number", number_core_key(raw_norm) or squash_text(raw_norm)
    return kind, flat_text(raw_norm)


def _clean_amount_key(raw: str) -> str:
    s = flat_text(raw).replace(",", "")
    m = re.fullmatch(r"([a-z]{3}\s+)?(\d+(?:\.\d+)?)", s)
    if m:
        cur = (m.group(1) or "").upper()
        val_f = float(m.group(2))
        num_s = str(int(round(val_f))) if abs(val_f - round(val_f)) < 1e-4 else f"{val_f:.2f}".rstrip("0").rstrip(".")
        return (cur + num_s).strip()
    m2 = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%.*", s)
    if m2:
        rf = float(m2.group(1))
        rs = str(int(rf)) if rf.is_integer() else f"{rf:g}"
        unit = "per month" if ("month" in s or "p.m" in s) else "per annum"
        return f"{rs}% {unit}"
    return s


def _parse_amount_num(norm_str: str) -> Tuple[str, Optional[float]]:
    s = norm_str.strip()
    m = re.fullmatch(r"(?:([A-Z]{3})\s+)?(\d+(?:\.\d+)?)", s)
    if m:
        return (m.group(1) or "INR"), float(m.group(2))
    m_rate = re.fullmatch(r"(\d+(?:\.\d+)?)%\s*.*", s)
    if m_rate:
        return "RATE", float(m_rate.group(1))
    return "", None


def _line_context_for_span(lines: List[Tuple[int, int, str]], start: int, end: int) -> str:
    for a, b, txt in lines:
        if a <= start <= b or a <= end <= b:
            return txt
    return ""


def _context_score(fact: Dict[str, Any], surrounding_line: str) -> float:
    about_toks = context_tokens(str(fact.get("about") or ""))
    line_toks = context_tokens(surrounding_line)
    if not about_toks or not line_toks:
        return 0.0
    shared = about_toks & line_toks
    return len(shared) / max(1, min(len(about_toks), 6))


def _digits_edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if abs(len(a) - len(b)) > 2:
        return 99
    # Simple Levenshtein for tiny strings (<= 20 chars)
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev = dp[0]
        dp[0] = i
        for j, cb in enumerate(b, 1):
            cur = dp[j]
            dp[j] = prev if ca == cb else 1 + min(prev, dp[j], dp[j - 1])
            prev = cur
    return dp[-1]


_PRECEDENT_LINE_RE = re.compile(
    r"(?:\(\d{4}\)|\b\d{4})\s*\(?\d+\)?\s*(?:SCC|SCR|SCALE)|AIR\s+\d{4}\s+[A-Z]|\b\d{4}\s+(?:INSC|SCC\s+OnLine|CrLJ)\b",
    re.I,
)
_VS_CLAUSE_RE = re.compile(r"\b(?:v\.?|vs\.?|versus)\s+[^:;\n(]{2,80}", re.I)


def _precedent_party_spans(text: str) -> List[Tuple[int, int]]:
    """Return character spans of cited-precedent party names (e.g. 'v. State of U.P.' on reporter-citation lines)."""
    blocked: List[Tuple[int, int]] = []
    pos = 0
    for raw_ln in (text or "").splitlines(keepends=True):
        if _PRECEDENT_LINE_RE.search(raw_ln):
            for vm in _VS_CLAUSE_RE.finditer(raw_ln):
                # Mask the respondent after 'v.' and petitioner before 'v.' stopping at clause punctuation!
                a = max(0, vm.start() - 50)
                for sep in (";", ":", ". "):
                    sidx = raw_ln.rfind(sep, a, vm.start())
                    if sidx != -1:
                        a = max(a, sidx + len(sep))
                b = vm.end()
                blocked.append((pos + a, pos + b))
        pos += len(raw_ln)
    return blocked


class DraftPartyIndex:
    """Pre-tokenised draft scan index so 50+ party checks on 40-page drafts take < 0.05s."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.text_ascii_digs = text.translate({ord("०") + i: ord("0") + i for i in range(10)})
        self.text_lower = self.text_ascii_digs.lower()
        self.blocked_spans = _precedent_party_spans(self.text_ascii_digs)
        clean_scan = devanagari_digits(self.text)
        clean_scan = re.sub(r"\bco[\-\s]*operative\b", "cooperative", clean_scan, flags=re.I)
        clean_scan = re.sub(r"\(\s*p\s*\)\s*(?=ltd|limited)", " private ", clean_scan, flags=re.I)
        clean_scan = re.sub(r"\bm\s*/\s*s\.?\b", "  ", clean_scan, flags=re.I)
        clean_scan = re.sub(r"\b(?:s|d|w|c|r)\s*/\s*o\.?\b", "  ", clean_scan, flags=re.I)
        word_spans = [
            (m.start(), m.end(), m.group(0))
            for m in re.finditer(r"[A-Za-z\u0900-\u097f']+", clean_scan)
            if not any(ba <= m.start() and m.end() <= bb for ba, bb in self.blocked_spans)
        ]
        skip_titles = {
            "shri", "smt", "sri", "sh", "mr", "mrs", "ms", "mst", "dr", "prof", "late", "adv", "advocate",
            "justice", "hon'ble", "honble", "ld", "learned", "kum", "kumari", "ku", "messrs", "capt", "col", "maj",
            "er", "ca", "the", "of", "and",
            "श्री", "श्रीमती", "डॉ", "स्व", "कु",
        }
        rep = {
            "pvt": "private", "ltd": "limited", "corp": "corporation", "co": "company",
            "govt": "government", "dept": "department", "univ": "university", "assn": "association",
            "assoc": "association", "soc": "society", "coop": "cooperative", "dist": "district",
            "hosp": "hospital", "inst": "institute", "edu": "education", "natl": "national",
            "secy": "secretary", "commr": "commissioner", "engg": "engineering",
        }
        self.spans: List[Tuple[int, int, str]] = []
        self.phon: List[str] = []
        self.tok_pos: Dict[str, List[int]] = {}
        self.phon_pos: Dict[str, List[int]] = {}
        self.cross_phon_pos: Dict[str, List[int]] = {}
        self.init_pos: Dict[str, List[int]] = {}
        self._phon_cache: Dict[str, str] = {}
        self._cross_phon_cache: Dict[str, str] = {}
        for a, b, w in word_spans:
            wl = w.strip(".").lower()
            if not wl or wl in skip_titles:
                continue
            wl = rep.get(wl, wl)
            idx = len(self.spans)
            pk = self.get_phon(wl)
            ck = self.get_cross_phon(wl)
            self.spans.append((a, b, wl))
            self.phon.append(pk)
            self.tok_pos.setdefault(wl, []).append(idx)
            if pk:
                self.phon_pos.setdefault(pk, []).append(idx)
                self.init_pos.setdefault(pk[0], []).append(idx)
            if ck:
                self.cross_phon_pos.setdefault(ck, []).append(idx)

    def get_phon(self, tok: str) -> str:
        res = self._phon_cache.get(tok)
        if res is None:
            res = phonetic_name_key(tok)
            self._phon_cache[tok] = res
        return res

    def get_cross_phon(self, tok: str) -> str:
        res = self._cross_phon_cache.get(tok)
        if res is None:
            res = cross_script_phonetic_key(tok)
            self._cross_phon_cache[tok] = res
        return res


def _party_token_matches(sheet_toks: List[str], window_toks: List[str], idx_obj: Optional[DraftPartyIndex] = None) -> bool:
    """Match party name allowing initials ('V.' -> 'Vilas') and Devanagari <-> Latin phonetic keys."""
    if not sheet_toks or len(window_toks) != len(sheet_toks):
        return False
    has_full_token = False
    for st, wt in zip(sheet_toks, window_toks):
        both_ascii = st.isascii() and wt.isascii()
        if both_ascii:
            if st == wt:
                if len(st) >= 2:
                    has_full_token = True
                continue
            if len(sheet_toks) >= 2 and (len(wt) == 1 and st.startswith(wt)):
                continue
            if len(sheet_toks) >= 2 and (len(st) == 1 and wt.startswith(st)):
                continue
            return False
        else:
            sk = idx_obj.get_cross_phon(st) if idx_obj else cross_script_phonetic_key(st)
            wk = idx_obj.get_cross_phon(wt) if idx_obj else cross_script_phonetic_key(wt)
            if not sk or not wk:
                return False
            if sk == wk:
                if len(st) >= 2 and len(wt) >= 2:
                    has_full_token = True
                continue
            if len(sheet_toks) >= 2 and ((len(wt) == 1 or len(wk) == 1) and sk.startswith(wk)):
                continue
            if len(sheet_toks) >= 2 and ((len(st) == 1 or len(sk) == 1) and wk.startswith(sk)):
                continue
            return False
    return has_full_token


def _find_party_in_text(
    text: str,
    party_name: str,
    other_party_norms: set[str],
    pidx: Optional[DraftPartyIndex] = None,
) -> Tuple[str, Optional[str], Optional[str], Optional[str]]:
    """Search draft text for party_name -> returns (status, in_draft, draft_value, why)."""
    s_toks = expand_org_abbrevs(extract_party_tokens(party_name))
    if not s_toks:
        return "missing", None, None, None

    didx = pidx or DraftPartyIndex(text)
    raw_clean = re.sub(r"\s+", " ", devanagari_digits(party_name)).strip()
    if raw_clean and len(raw_clean) >= 2:
        parts = [p for p in raw_clean.split() if p]
        if parts and parts[-1].lower() in didx.text_lower:
            pat = re.compile(
                r"(?<![A-Za-z0-9\u0900-\u097f])" + r"[\s,.\-]+".join(re.escape(p) for p in parts) + r"(?![A-Za-z0-9\u0900-\u097f])",
                re.I,
            )
            for m in pat.finditer(didx.text_ascii_digs):
                if any(ba <= m.start() and m.end() <= bb for ba, bb in didx.blocked_spans):
                    continue
                matched_sub = text[m.start():m.end()]
                clean_val = " ".join(
                    (w.capitalize() if w.isascii() else w)
                    for w in expand_org_abbrevs(extract_party_tokens(matched_sub))
                )
                return "present", matched_sub, clean_val or party_name, None

    n_st = len(s_toks)
    # 1. Exact / initial / phonetic match indexed by anchor tokens (O(occurrences) instead of O(N))
    candidate_seqs: List[List[str]] = [s_toks]
    if n_st >= 3:
        candidate_seqs.append([s_toks[0], s_toks[-1]])
        # Joined leading initials ("S. K. Verma" <-> "SK Verma", "M. P. Arya" <-> "MP Arya")
        if all(len(t) == 1 for t in s_toks[:-1]):
            joined_init = ["".join(s_toks[:-1]), s_toks[-1]]
            if joined_init not in candidate_seqs:
                candidate_seqs.append(joined_init)
        elif len(s_toks[0]) >= 2 and len(s_toks[1]) >= 2:
            # First+middle initials joined ("Sunita Vilas Deshmukh" -> "sv deshmukh")
            init_pair = [s_toks[0][0] + s_toks[1][0], s_toks[-1]]
            if init_pair not in candidate_seqs:
                candidate_seqs.append(init_pair)
    elif n_st == 2 and len(s_toks[0]) in (2, 3) and s_toks[0].isascii():
        # Split joined initials ("SK Verma" -> ["s", "k", "verma"])
        split_init = list(s_toks[0]) + [s_toks[1]]
        if split_init not in candidate_seqs:
            candidate_seqs.append(split_init)
    # Drop trailing corporate legal suffixes when remaining name has >= 2 tokens
    _corp_tail = {"private", "limited", "llp", "corporation", "company", "inc", "ltd", "pvt"}
    core_org = list(s_toks)
    while len(core_org) > 2 and core_org[-1] in _corp_tail:
        core_org.pop()
    if core_org != s_toks and len(core_org) >= 2 and core_org not in candidate_seqs:
        candidate_seqs.append(core_org)
    # Also support multi-alias names like "Gollara Bheemaiah @ Gollara Sannabheemaiah" or "(through ...)"
    if "@" in party_name or " alias " in party_name.lower():
        for part in re.split(r"\s*(?:@|\balias\b)\s*", party_name, flags=re.I):
            ptoks = expand_org_abbrevs(extract_party_tokens(part))
            if (len(ptoks) >= 2 or (len(ptoks) == 1 and len(ptoks[0]) >= 4)) and ptoks not in candidate_seqs:
                candidate_seqs.append(ptoks)
    elif "(" in party_name:
        stripped_p = re.sub(r"\([^)]*\)", " ", party_name).strip()
        stoks = expand_org_abbrevs(extract_party_tokens(stripped_p))
        if len(stoks) >= 2 and stoks not in candidate_seqs:
            candidate_seqs.append(stoks)

    # Expand common Indian state / institutional abbreviations bidirectionally
    _abbrev_expansions = {
        ("up",): ["uttar", "pradesh"],
        ("u", "p"): ["uttar", "pradesh"],
        ("uttar", "pradesh"): ["up"],
        ("mp",): ["madhya", "pradesh"],
        ("m", "p"): ["madhya", "pradesh"],
        ("madhya", "pradesh"): ["mp"],
        ("ap",): ["andhra", "pradesh"],
        ("a", "p"): ["andhra", "pradesh"],
        ("hp",): ["himachal", "pradesh"],
        ("h", "p"): ["himachal", "pradesh"],
        ("uoi",): ["union", "india"],
        ("union", "india"): ["uoi"],
        ("cpio",): ["central", "public", "information", "officer"],
        ("central", "public", "information", "officer"): ["cpio"],
        ("pio",): ["public", "information", "officer"],
        ("public", "information", "officer"): ["pio"],
        ("sbi",): ["state", "bank", "india"],
        ("state", "bank", "india"): ["sbi"],
        ("rbi",): ["reserve", "bank", "india"],
        ("pnb",): ["punjab", "national", "bank"],
        ("punjab", "national", "bank"): ["pnb"],
        ("bob",): ["bank", "baroda"],
        ("bank", "baroda"): ["bob"],
        ("boi",): ["bank", "india"],
        ("wb",): ["west", "bengal"],
        ("west", "bengal"): ["wb"],
        ("mh",): ["maharashtra"],
        ("tn",): ["tamil", "nadu"],
        ("rj",): ["rajasthan"],
        ("gj",): ["gujarat"],
        ("dl",): ["delhi"],
        ("lic",): ["life", "insurance", "corporation"],
        ("cbi",): ["central", "bureau", "investigation"],
        ("sho",): ["station", "house", "officer"],
        ("io",): ["investigating", "officer"],
        ("dm",): ["district", "magistrate"],
        ("sdo",): ["sub", "divisional", "officer"],
        ("bdo",): ["block", "development", "officer"],
    }
    # Compound Indian name joins (e.g. "Ram Kumar Sharma" <-> "Ramkumar Sharma")
    for k_j in range(len(s_toks) - 1):
        if len(s_toks[k_j]) >= 2 and len(s_toks[k_j + 1]) >= 2 and s_toks[k_j].isascii() and s_toks[k_j + 1].isascii():
            joined_seq = s_toks[:k_j] + [s_toks[k_j] + s_toks[k_j + 1]] + s_toks[k_j + 2 :]
            if joined_seq not in candidate_seqs:
                candidate_seqs.append(joined_seq)
    for base_seq in list(candidate_seqs):
        for pat_t, rep_t in _abbrev_expansions.items():
            plen = len(pat_t)
            for idx_k in range(len(base_seq) - plen + 1):
                if tuple(base_seq[idx_k : idx_k + plen]) == pat_t:
                    alt_seq = base_seq[:idx_k] + rep_t + base_seq[idx_k + plen :]
                    if alt_seq and alt_seq not in candidate_seqs:
                        candidate_seqs.append(alt_seq)

    spans = didx.spans
    n_spans = len(spans)
    for seq in candidate_seqs:
        L = len(seq)
        if L > n_spans:
            continue
        anchor_offset = L - 1
        anchor_tok = seq[anchor_offset]
        cand_positions = list(didx.cross_phon_pos.get(didx.get_cross_phon(anchor_tok), ()))
        starts = [pos - anchor_offset for pos in cand_positions]
        if L >= 2 and len(seq[0]) >= 2:
            starts.extend(didx.cross_phon_pos.get(didx.get_cross_phon(seq[0]), ()))
        seen_s: set[int] = set()
        for i in starts:
            if i < 0 or i + L > n_spans or i in seen_s:
                continue
            seen_s.add(i)
            win = spans[i : i + L]
            if any(win[k + 1][0] - win[k][1] > 18 for k in range(L - 1)):
                continue
            win_toks = [t[2] for t in win]
            if _party_token_matches(seq, win_toks, didx):
                sub = text[win[0][0] : win[-1][1]].strip()
                norm_out = " ".join(
                    (w.capitalize() if w.isascii() else transliterate_devanagari(w).capitalize())
                    for w in win_toks
                )
                return "present", sub, norm_out, None
            if L == 2 and i + 3 <= n_spans:
                win3 = spans[i : i + 3]
                if len(win3[1][2]) == 1 and win3[1][0] - win3[0][1] <= 8 and win3[2][0] - win3[1][1] <= 8:
                    if _party_token_matches(seq, [win3[0][2], win3[2][2]], didx):
                        sub = text[win3[0][0] : win3[2][1]].strip()
                        norm_out = " ".join(
                            (w.capitalize() if w.isascii() else transliterate_devanagari(w).capitalize())
                            for w in (win3[0][2], win3[2][2])
                        )
                        return "present", sub, norm_out, None

    # 2. Check for single-token unique name
    if n_st == 1:
        st0 = s_toks[0]
        ck = didx.get_cross_phon(st0)
        for pos in didx.cross_phon_pos.get(ck, ()):
            a, b, wl = spans[pos]
            if st0.isascii() and wl.isascii():
                if wl == st0:
                    sub = text[a:b]
                    return "present", sub, sub, None
            else:
                sub = text[a:b]
                return "present", sub, sub if sub.isascii() else transliterate_devanagari(sub).capitalize(), None

    # 3. Check for misspelt / changed party name using anchor candidates sharing first/last token or initial
    s_str = " ".join(s_toks)
    s_phon_full = "".join(didx.get_phon(t) for t in s_toks)
    s_last = didx.get_phon(s_toks[-1]) if n_st >= 2 else ""
    cand_starts: set[int] = set()
    if n_st >= 2:
        for p in didx.tok_pos.get(s_toks[0], ()):
            cand_starts.add(p)
        for p in didx.phon_pos.get(s_last, ()):
            if p - (n_st - 1) >= 0:
                cand_starts.add(p - (n_st - 1))
        for p in didx.init_pos.get(didx.get_phon(s_toks[-1])[:1], ()):
            if p - (n_st - 1) >= 0 and len(spans[p][2]) >= 3:
                cand_starts.add(p - (n_st - 1))
    else:
        for p in didx.init_pos.get(didx.get_phon(s_toks[0])[:1], ()):
            cand_starts.add(p)

    best_chg: Optional[Tuple[float, int, int, str]] = None
    for i in sorted(cand_starts):
        if i < 0 or i + n_st > n_spans:
            continue
        win = spans[i : i + n_st]
        if any(win[k + 1][0] - win[k][1] > 12 for k in range(n_st - 1)):
            continue
        win_toks = [t[2] for t in win]
        cand_norm = " ".join(win_toks)
        if cand_norm in other_party_norms or any(f" {cand_norm} " in f" {op} " for op in other_party_norms):
            continue
        c_phon = "".join(didx.get_phon(t) for t in win_toks)
        if not c_phon:
            continue
        ratio_phon = difflib.SequenceMatcher(None, s_phon_full, c_phon).ratio()
        ratio_raw = difflib.SequenceMatcher(None, s_str, cand_norm).ratio() if cand_norm.isascii() and s_str.isascii() else ratio_phon
        ratio = max(ratio_phon, ratio_raw)
        tok_match_any = any(wt == st for wt, st in zip(win_toks, s_toks) if len(st) >= 3)
        if (n_st >= 2 and ((didx.get_phon(win_toks[-1]) == s_last and ratio >= 0.72) or (tok_match_any and ratio_raw >= 0.80))) or (n_st == 1 and ratio >= 0.80):
            if best_chg is None or ratio > best_chg[0]:
                best_chg = (ratio, win[0][0], win[-1][1], cand_norm)
    if best_chg is not None:
        _, a, b, cn = best_chg
        sub = text[a:b]
        disp = " ".join(w.capitalize() for w in cn.split())
        return "changed", sub, disp, f"spelling differs from {party_name}"

    return "missing", None, None, None


def _date_close_reason(sheet_d: str, draft_d: str, ctx_score: float) -> Optional[str]:
    if not (re.fullmatch(r"\d{4}-\d{2}-\d{2}", sheet_d) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", draft_d)):
        return None
    sy, sm, sd = map(int, sheet_d.split("-"))
    dy, dm, dd = map(int, draft_d.split("-"))
    if sy == dy and sm == dd and sd == dm and sm != sd:
        return f"day and month swapped from {sheet_d}"
    import datetime
    try:
        diff = abs((datetime.date(dy, dm, dd) - datetime.date(sy, sm, sd)).days)
    except ValueError:
        return None
    if diff == 1:
        return f"one day off from {sheet_d}"
    if 2 <= diff <= 3 or (4 <= diff <= 14 and ctx_score > 0.0):
        return f"{diff} days off from {sheet_d}"
    if sm == dm and sd == dd and abs(sy - dy) == 1:
        return f"year off by 1 from {sheet_d}"
    if sy == dy and sm == dm and _digits_edit_distance(f"{sd:02d}", f"{dd:02d}") <= 1 and (ctx_score > 0.0 or diff <= 10):
        return f"day digit changed from {sheet_d}"
    if ctx_score >= 0.45:
        return f"date differs from {sheet_d}"
    return None


def _amount_close_reason(sheet_n: str, draft_n: str, ctx_score: float) -> Optional[str]:
    sc, sv = _parse_amount_num(sheet_n)
    dc, dv = _parse_amount_num(draft_n)
    if sc != dc or sv is None or dv is None:
        return None
    if sc == "RATE":
        if sv == dv and sheet_n != draft_n and ctx_score >= 0.2:
            return f"rate period differs from {sheet_n}"
        if sv != dv and (abs(sv - dv) <= 15.0 or ctx_score >= 0.2 or _digits_edit_distance(str(int(round(sv))), str(int(round(dv)))) <= 1):
            return f"rate differs from {sheet_n}"
        return None
    s_int, d_int = str(int(round(sv))), str(int(round(dv)))
    if len(s_int) == len(d_int):
        diffs = sum(1 for a, b in zip(s_int, d_int) if a != b)
        if diffs == 1:
            return f"one digit changed from {sheet_n}"
        if sorted(s_int) == sorted(d_int) and diffs == 2:
            return f"two digits swapped from {sheet_n}"
    if dv in (sv * 10, sv * 100, sv / 10, sv / 100) and sv >= 1000:
        return f"scale/lakh-crore slip from {sheet_n}"
    if _digits_edit_distance(s_int, d_int) == 1 and len(s_int) >= 4:
        return f"digit added/omitted from {sheet_n}"
    if ctx_score >= 0.5:
        return f"amount differs from {sheet_n}"
    return None


def _number_close_reason(sheet_n: str, draft_n: str, ctx_score: float) -> Optional[str]:
    if not sheet_n or not draft_n:
        return None
    # Split alpha/numeric core
    sd = re.sub(r"[^0-9/]", "", sheet_n)
    dd = re.sub(r"[^0-9/]", "", draft_n)
    if not sd or not dd:
        return None
    if "/" in sd and "/" in dd:
        sp1, sp2 = sd.split("/", 1), dd.split("/", 1)
        if sp1[0] == sp2[0] and _digits_edit_distance(sp1[1], sp2[1]) == 1:
            return f"year/suffix differs from {sheet_n}"
        if sp1[1] == sp2[1] and 1 <= _digits_edit_distance(sp1[0], sp2[0]) <= 2 and sorted(sp1[0]) == sorted(sp2[0]):
            return f"digits swapped from {sheet_n}"
        if sp1[1] == sp2[1] and _digits_edit_distance(sp1[0], sp2[0]) == 1:
            return f"number differs from {sheet_n}"
    if _digits_edit_distance(sd, dd) <= 2 and len(sd) >= 4 and (ctx_score >= 0.25 or sorted(sd) == sorted(dd)):
        return f"number differs from {sheet_n}"
    if ctx_score >= 0.6:
        return f"number differs from {sheet_n}"
    return None


def _law_close_reason(sheet_n: str, draft_n: str, ctx_score: float) -> Optional[str]:
    # Extract leading act token for statutes
    ms = re.match(r"^([a-z]+)(.+)$", sheet_n)
    md = re.match(r"^([a-z]+)(.+)$", draft_n)
    if ms and md and ms.group(1) == md.group(1) and ms.group(2) != md.group(2):
        # Require either context overlap or close provision number so unrelated added sections aren't stolen
        if ctx_score > 0.0 or _digits_edit_distance(ms.group(2), md.group(2)) <= 1:
            return f"different provision of same Act ({sheet_n})"
        return None
    # Citations e.g. 20133scc330 vs 20133scc339
    if _digits_edit_distance(sheet_n, draft_n) == 1 and len(sheet_n) >= 8:
        return f"citation differs from {sheet_n}"
    if ctx_score >= 0.7:
        return f"provision differs from {sheet_n}"
    return None


_BARE_TABLE_AMT_RE = re.compile(r"^(?:[A-Z]{3}\s+)?\d[\d,]*(?:\.\d+)?(?:\s*%.*)?$", re.I)
_INDIAN_COMMA_AMT_RE = re.compile(r"(?<![\d./-])(\d{1,3}(?:,\d{2})+,\d{3}|\d{1,3},\d{3})(?:\.\d{1,2})?(?![\d])")


def _build_sheet_source_pools(sheets: Sequence[Dict[str, Any]], typed_text: str) -> Tuple[set[str], set[str], set[str], set[str]]:
    """Build sets of sourced canonical values from ALL sheet fields (including `about`/tables) + `typed_by_lawyer`."""
    sourced_dates: set[str] = set()
    sourced_amounts: set[str] = set()
    sourced_numbers: set[str] = set()
    sourced_laws: set[str] = set()
    raw_snippets: List[str] = []
    if typed_text:
        raw_snippets.append(typed_text)

    for sh in sheets or []:
        if not isinstance(sh, dict):
            continue
        for f in sh.get("facts") or []:
            if not isinstance(f, dict):
                continue
            kind, norm_val = _fact_canonical_targets(f)
            if kind == "event" or (kind == "deadline" and re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", norm_val)):
                sourced_dates.add(norm_val)
            elif kind == "amount":
                sourced_amounts.add(norm_val)
            elif kind == "number":
                sourced_numbers.add(norm_val)
            elif kind == "law":
                sourced_laws.add(norm_val)
            for fld in ("value", "about", "quote", "normalised"):
                val = f.get(fld)
                if isinstance(val, str) and val.strip():
                    raw_snippets.append(val.strip())
        for tb in sh.get("tables") or []:
            if not isinstance(tb, dict):
                continue
            for row in tb.get("rows") or []:
                for cell in (row.get("cells") or []) if isinstance(row, dict) else []:
                    cs = str(cell).strip()
                    if not cs:
                        continue
                    raw_snippets.append(cs)
                    # Table cells store normalised dates & bare numeric amounts without 'Rs.' per FORMAT.md
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{4}-\d{2}", cs):
                        sourced_dates.add(cs)
                    elif _BARE_TABLE_AMT_RE.fullmatch(cs):
                        ak = _clean_amount_key(cs)
                        if ak:
                            sourced_amounts.add(ak)

    if raw_snippets:
        # Deduplicate strings and join with newlines to scan once via extract_mentions
        joined = "\n".join(dict.fromkeys(raw_snippets))
        for m in extract_mentions(joined):
            if m.kind == "event":
                sourced_dates.add(m.normalised)
            elif m.kind == "amount":
                sourced_amounts.add(_clean_amount_key(m.normalised))
            elif m.kind == "number":
                nk = number_core_key(m.normalised)
                if nk:
                    sourced_numbers.add(nk)
            elif m.kind == "law":
                sourced_laws.add(law_canonical_key(m.normalised))
        # Also absorb bare Indian comma-formatted numbers in typed text, about, or table cells
        for cm in _INDIAN_COMMA_AMT_RE.finditer(devanagari_digits(joined)):
            sourced_amounts.add(_clean_amount_key(cm.group(0)))
    return sourced_dates, sourced_amounts, sourced_numbers, sourced_laws


_NUM_SYNONYM_GROUPS = [
    {"FIR", "CRIME", "CASE", "CC", "CR", "GR", "GD", "DD", "DIARY", "DY", "COMPLAINT", "DISPUTE", "APPLICATION", "APPEAL", "SUIT", "CS", "RCS", "OS", "WP", "CWP", "SLP", "MA", "MAC", "MACP", "MC", "SC", "ST", "IA", "OA", "SA", "TA", "CP", "CT"},
    {"ACCOUNT", "AC", "BANK"},
    {"CHEQUE", "CHQ", "DD", "UTR", "NEFT", "RTGS"},
    {"LICENCE", "LICENSE", "DL"},
    {"LOAN", "ID"},
    {"SURVEY", "SY", "CTS", "GAT", "GUT", "PLOT", "PREMISES", "FLAT", "HOUSE", "H", "KHATA", "KHASRA", "PATTA"},
    {"DOC", "DOCUMENT", "REG", "DEED", "SALE"},
    {"SPEED", "POST", "ARTICLE", "TRACKING", "CONSIGNMENT"},
    {"MLC", "PMR", "FSL", "MR"},
]


def _compatible_num_prefixes(p1: str, p2: str) -> bool:
    if p1 == p2:
        return True
    for grp in _NUM_SYNONYM_GROUPS:
        if p1 in grp and p2 in grp:
            return True
    return False


def _num_tokens_equivalent(a: str, b: str) -> bool:
    """Compare numeric identifier cores tolerating hyphen/space removal, leading zeros, and 2-vs-4 digit year suffix."""
    if a == b:
        return True
    ca = re.sub(r"[\s\-]", "", a)
    cb = re.sub(r"[\s\-]", "", b)
    if ca == cb:
        return True
    # Leading-zero equivalence on pure digit IDs >= 4 chars (e.g. '004512' <-> '4512')
    if ca.isdigit() and cb.isdigit() and max(len(ca), len(cb)) >= 4 and ca.lstrip("0") == cb.lstrip("0"):
        return True
    # 2-digit vs 4-digit year suffix after slash (e.g. '238/25' <-> '238/2025')
    if "/" in ca and "/" in cb:
        a1, a2 = ca.split("/", 1)
        b1, b2 = cb.split("/", 1)
        if a1.lstrip("0") == b1.lstrip("0") and a2.isdigit() and b2.isdigit():
            if (len(a2) == 4 and len(b2) == 2 and a2.endswith(b2)) or (len(b2) == 4 and len(a2) == 2 and b2.endswith(a2)):
                return True
    return False


def _match_mention_exact(kind: str, sheet_norm: str, m: Mention) -> Tuple[bool, float]:
    if kind == "event":
        return (m.kind == "event" and m.normalised == sheet_norm), 0.5
    if kind == "deadline":
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{4}-\d{2}|\d{4}", sheet_norm):
            return (m.kind == "event" and m.normalised == sheet_norm), 0.5
        return (m.kind == "deadline" and flat_text(m.normalised) == flat_text(sheet_norm)), 0.5
    if kind == "amount":
        return (m.kind == "amount" and _clean_amount_key(m.normalised) == sheet_norm), 0.5
    if kind == "number":
        if m.kind != "number":
            return False, 0.0
        if _num_tokens_equivalent(m.normalised, sheet_norm):
            return True, 0.5
        if " " not in m.normalised and " " in sheet_norm:
            _, score_s = sheet_norm.rsplit(" ", 1)
            if _num_tokens_equivalent(m.normalised, score_s):
                return True, 0.0
        if " " in sheet_norm and " " in m.normalised:
            sp, score_s = sheet_norm.rsplit(" ", 1)
            mp, score_m = m.normalised.rsplit(" ", 1)
            if _num_tokens_equivalent(score_s, score_m) and _compatible_num_prefixes(sp, mp):
                return True, 0.25
        return False, 0.0
    if kind == "law":
        return (m.kind == "law" and law_canonical_key(m.normalised) == sheet_norm), 0.5
    return False, 0.0


def check(draft: Dict[str, Any], sheets: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Deterministically compare draft text against extracted fact sheets (ZERO model calls)."""
    draft_id = str(draft.get("draft_id") or "")
    text = str(draft.get("text") or "")
    typed = str(draft.get("typed_by_lawyer") or "")

    flat_items = _flatten_sheet_facts(sheets)
    lines = split_lines_with_spans(text)
    draft_mentions = extract_mentions(text)
    # O(N) single-pass pointer scan to attach line context & precomputed token sets to mentions
    line_toks_cache: Dict[int, set[str]] = {}
    mention_line_toks: List[set[str]] = []
    l_idx = 0
    n_lines = len(lines)
    for m in draft_mentions:
        while l_idx < n_lines - 1 and lines[l_idx][1] < m.start:
            l_idx += 1
        if l_idx < n_lines:
            lt = line_toks_cache.get(l_idx)
            if lt is None:
                lt = context_tokens(lines[l_idx][2])
                line_toks_cache[l_idx] = lt
            mention_line_toks.append(lt)
        else:
            mention_line_toks.append(set())

    party_idx = DraftPartyIndex(text)

    all_party_norms = {
        " ".join(expand_org_abbrevs(extract_party_tokens(str(it["fact"].get("normalised") or it["fact"].get("value") or ""))))
        for it in flat_items
        if it["fact"].get("kind") == "party"
    }

    report_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    used_mention_indices: set[int] = set()
    comparable_items: List[Tuple[int, Dict[str, Any], str, str, set[str]]] = []

    for idx, it in enumerate(flat_items):
        fid_file = it["file_id"]
        f = it["fact"]
        fid_fact = str(f.get("id") or "")
        imp = str(f.get("importance") or "important")
        kind = str(f.get("kind") or "")
        if kind not in COMPARABLE_KINDS:
            report_by_key[(fid_file, fid_fact)] = {
                "file_id": fid_file,
                "fact_id": fid_fact,
                "importance": imp,
                "status": "not_compared",
                "in_draft": None,
                "draft_value": None,
            }
            continue
        if kind == "party":
            pname = str(f.get("normalised") or f.get("value") or "")
            others = all_party_norms - {" ".join(expand_org_abbrevs(extract_party_tokens(pname)))}
            st, in_dr, dr_val, why = _find_party_in_text(text, pname, others, party_idx)
            rec: Dict[str, Any] = {
                "file_id": fid_file,
                "fact_id": fid_fact,
                "importance": imp,
                "status": st,
                "in_draft": in_dr,
                "draft_value": dr_val,
            }
            if st == "changed" and why:
                rec["why"] = why
            report_by_key[(fid_file, fid_fact)] = rec
            continue
        norm_kind, norm_target = _fact_canonical_targets(f)
        comparable_items.append((idx, it, norm_kind, norm_target, context_tokens(str(f.get("about") or ""))))

    # Index draft mentions by kind -> only compare matching kinds instead of full Cartesian product!
    mentions_by_kind: Dict[str, List[int]] = {}
    for m_i, m in enumerate(draft_mentions):
        mentions_by_kind.setdefault(m.kind, []).append(m_i)

    def _fast_ctx_score(about_t: set[str], m_i: int) -> float:
        lt = mention_line_toks[m_i]
        if not about_t or not lt:
            return 0.0
        return len(about_t & lt) / max(1, min(len(about_t), 6))

    # Pass A: Exact (`present`) assignments scored globally by (unclaimed bonus, context overlap)
    exact_pairs: List[Tuple[float, int, int]] = []
    for c_i, (orig_i, it, nk, nt, about_t) in enumerate(comparable_items):
        cand_kind = "event" if (nk == "deadline" and re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{4}-\d{2}|\d{4}", nt)) else nk
        for m_i in mentions_by_kind.get(cand_kind, ()):
            m = draft_mentions[m_i]
            ok_ex, bonus = _match_mention_exact(nk, nt, m)
            if ok_ex:
                c_score = _fast_ctx_score(about_t, m_i)
                exact_pairs.append((c_score * 10.0 + bonus, c_i, m_i))

    valid_mention_indices: set[int] = {m_i for _, _, m_i in exact_pairs}

    matched_ci: set[int] = set()
    for c_score, c_i, m_i in sorted(exact_pairs, key=lambda x: (-x[0], x[1], x[2])):
        if c_i in matched_ci or m_i in used_mention_indices:
            continue
        matched_ci.add(c_i)
        used_mention_indices.add(m_i)
        it = comparable_items[c_i][1]
        f = it["fact"]
        m = draft_mentions[m_i]
        out_val = m.normalised
        if f.get("kind") in ("event", "deadline", "amount", "law", "number") and str(f.get("normalised") or ""):
            out_val = str(f.get("normalised"))
        report_by_key[(it["file_id"], str(f.get("id")))] = {
            "file_id": it["file_id"],
            "fact_id": str(f.get("id")),
            "importance": str(f.get("importance") or "important"),
            "status": "present",
            "in_draft": m.in_draft,
            "draft_value": out_val,
        }

    for c_score, c_i, m_i in sorted(exact_pairs, key=lambda x: (-x[0], x[1], x[2])):
        if c_i in matched_ci:
            continue
        it = comparable_items[c_i][1]
        f = it["fact"]
        if f.get("kind") in ("law", "number") or c_score >= 4.5:
            matched_ci.add(c_i)
            m = draft_mentions[m_i]
            report_by_key[(it["file_id"], str(f.get("id")))] = {
                "file_id": it["file_id"],
                "fact_id": str(f.get("id")),
                "importance": str(f.get("importance") or "important"),
                "status": "present",
                "in_draft": m.in_draft,
                "draft_value": str(f.get("normalised") or m.normalised),
            }

    # Pass A2: Context-guarded fallback for prefix-dropped short numeric IDs (e.g. "KHATA 86", "RECEIPT 562")
    # and unreported case citations (e.g. "A v. B, S.A. No. 961/2016")
    line_records = [(a, b, txt, context_tokens(txt)) for a, b, txt in lines if txt.strip()]
    for c_i, (_, it, nk, nt, about_t) in enumerate(comparable_items):
        if c_i in matched_ci:
            continue
        f = it["fact"]
        if nk == "number":
            m_tail = re.search(r"^(?:([A-Z]+)\s+)?(\d{1,7})$", nt)
            if m_tail:
                pref_word, tail_dig = (m_tail.group(1) or "").lower(), m_tail.group(2)
                dig_re = re.compile(r"(?<!\d)" + re.escape(tail_dig) + r"(?!\d)")
                best_hit: Optional[Tuple[int, str, int, int]] = None
                for a, b, txt, ltoks in line_records:
                    if not dig_re.search(txt):
                        continue
                    ov = len(about_t & ltoks)
                    if pref_word and len(pref_word) >= 3 and pref_word in ltoks:
                        ov += 2
                    if ov >= 2:
                        m_dig = dig_re.search(txt)
                        if best_hit is None or ov > best_hit[0]:
                            best_hit = (ov, m_dig.group(0), a + m_dig.start(), a + m_dig.end())
                if best_hit is not None:
                    _, msub, sa, sb = best_hit
                    matched_ci.add(c_i)
                    for m_i, dm in enumerate(draft_mentions):
                        if not (dm.end <= sa or dm.start >= sb):
                            used_mention_indices.add(m_i)
                    report_by_key[(it["file_id"], str(f.get("id")))] = {
                        "file_id": it["file_id"],
                        "fact_id": str(f.get("id")),
                        "importance": str(f.get("importance") or "important"),
                        "status": "present",
                        "in_draft": msub,
                        "draft_value": str(f.get("normalised") or nt),
                    }
            else:
                # Alphanumeric exhibit/survey/gat/parcel codes like P-8, 45/2A, CW1/E
                parts_nt = nt.split(" ", 1)
                core_id = parts_nt[-1]
                pref_word = parts_nt[0].lower() if len(parts_nt) == 2 else ""
                if re.search(r"[/-]", core_id) and len(core_id) >= 3 and re.search(r"\d", core_id):
                    pat_parts = [re.escape(seg) for seg in re.split(r"[\s\-]+", core_id) if seg]
                    id_re = re.compile(r"(?<![A-Za-z0-9])" + r"[\s\-]*".join(pat_parts) + r"(?![A-Za-z0-9])", re.I)
                    best_alpha: Optional[Tuple[int, str, int, int]] = None
                    for a, b, txt, ltoks in line_records:
                        m_id = id_re.search(devanagari_digits(txt))
                        if not m_id:
                            continue
                        ov = len(about_t & ltoks)
                        if pref_word and len(pref_word) >= 2 and pref_word in ltoks:
                            ov += 2
                        if ov >= 1 or len(core_id) >= 6 or (re.search(r"[A-Za-z]", core_id) and re.search(r"\d", core_id) and len(core_id) >= 4):
                            if best_alpha is None or ov > best_alpha[0]:
                                best_alpha = (ov, txt[m_id.start():m_id.end()], a + m_id.start(), a + m_id.end())
                    if best_alpha is not None:
                        _, msub, sa, sb = best_alpha
                        matched_ci.add(c_i)
                        for m_i, dm in enumerate(draft_mentions):
                            if not (dm.end <= sa or dm.start >= sb):
                                used_mention_indices.add(m_i)
                        report_by_key[(it["file_id"], str(f.get("id")))] = {
                            "file_id": it["file_id"],
                            "fact_id": str(f.get("id")),
                            "importance": str(f.get("importance") or "important"),
                            "status": "present",
                            "in_draft": msub,
                            "draft_value": str(f.get("normalised") or nt),
                        }
        elif nk in ("event", "deadline") and re.fullmatch(r"(?:18|19|20)\d{2}", nt):
            yr_re = re.compile(r"(?<![\d./-])" + re.escape(nt) + r"(?![\d/-])(?!\.\d)")
            best_yr: Optional[Tuple[int, str]] = None
            for a, b, txt, ltoks in line_records:
                ov = len(about_t & ltoks)
                if ov < 2:
                    continue
                for m_yr in yr_re.finditer(devanagari_digits(txt)):
                    abs_a, abs_b = a + m_yr.start(), a + m_yr.end()
                    # Never match a year inside an already-extracted full date or case/FIR number!
                    if any(not (abs_b <= dm.start or abs_a >= dm.end) for dm in draft_mentions):
                        continue
                    raw_yr = txt[m_yr.start() : m_yr.end()]
                    if best_yr is None or ov > best_yr[0]:
                        best_yr = (ov, raw_yr)
            if best_yr is not None:
                matched_ci.add(c_i)
                report_by_key[(it["file_id"], str(f.get("id")))] = {
                    "file_id": it["file_id"],
                    "fact_id": str(f.get("id")),
                    "importance": str(f.get("importance") or "important"),
                    "status": "present",
                    "in_draft": best_yr[1],
                    "draft_value": nt,
                }
        elif nk == "law":
            raw_law = str(f.get("normalised") or f.get("value") or "")
            raw_low = raw_law.lower()
            is_unrep_cit = (" v. " in raw_low or " vs " in raw_low) and not re.search(r"\b(?:SCC|AIR|INSC|SCR)\b", raw_law, re.I)
            # Non-code legal authorities: GRs, notifications, circulars, High Court Rules, doctrines (never standard Act codes!)
            is_std_act = any(nt.startswith(ak) and nt[len(ak):len(ak) + 1].isdigit() for ak in ("bns", "bnss", "bsa", "ipc", "crpc", "cpc", "ni", "dpa", "iea", "constitution", "mva", "sra", "tpa"))
            is_non_code_law = (not is_std_act) and (
                is_unrep_cit
                or bool(re.search(r"\b(?:resolution|notification|circular|rules?|unreasonableness|estoppel|res\s+judicata|natural\s+justice|department\s+order)\b", raw_low))
            )
            if is_non_code_law:
                law_toks = context_tokens(raw_law)
                dig_groups = re.findall(r"\d+", flat_text(raw_law))
                # Strip standard year variants when comparing rules/notifications with dated GRs
                req_toks = {t for t in law_toks if not re.fullmatch(r"(?:18|19|20)\d{2}", t)} or law_toks
                if len(req_toks) >= 2:
                    best_ln: Optional[Tuple[float, str]] = None
                    for _, _, txt, ltoks in line_records:
                        if dig_groups and not any(d in flat_text(txt) for d in dig_groups):
                            continue
                        sh = len(req_toks & ltoks) / len(req_toks)
                        if sh >= (0.55 if is_unrep_cit else 0.70) and (best_ln is None or sh > best_ln[0]):
                            best_ln = (sh, txt.strip())
                    if best_ln is not None:
                        matched_ci.add(c_i)
                        sub = best_ln[1][:180]
                        if ": " in sub:
                            sub = sub.split(": ", 1)[1]
                        report_by_key[(it["file_id"], str(f.get("id")))] = {
                            "file_id": it["file_id"],
                            "fact_id": str(f.get("id")),
                            "importance": str(f.get("importance") or "important"),
                            "status": "present",
                            "in_draft": sub if sub in text else best_ln[1][:180],
                            "draft_value": raw_law,
                        }

    # Pass B: Near (`changed`) assignments over UNMATCHED comparable facts vs UNCLAIMED non-sheet-valid mentions
    near_pairs: List[Tuple[float, str, int, int]] = []
    for c_i, (_, it, nk, nt, about_t) in enumerate(comparable_items):
        if c_i in matched_ci:
            continue
        cand_kind = "event" if (nk == "deadline" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", nt)) else nk
        for m_i in mentions_by_kind.get(cand_kind, ()):
            if m_i in used_mention_indices or m_i in valid_mention_indices:
                continue
            m = draft_mentions[m_i]
            c_score = _fast_ctx_score(about_t, m_i)
            reason: Optional[str] = None
            if nk == "event" and m.kind == "event":
                reason = _date_close_reason(nt, m.normalised, c_score)
            elif nk == "deadline" and m.kind == "event" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", nt):
                reason = _date_close_reason(nt, m.normalised, c_score)
            elif nk == "amount" and m.kind == "amount":
                reason = _amount_close_reason(nt, _clean_amount_key(m.normalised), c_score)
            elif nk == "number" and m.kind == "number":
                reason = _number_close_reason(nt, m.normalised, c_score)
            elif nk == "law" and m.kind == "law":
                reason = _law_close_reason(nt, law_canonical_key(m.normalised), c_score)
            if reason:
                rank_score = c_score * 10.0 + (2.0 if "one day" in reason or "swapped" in reason else 1.0)
                near_pairs.append((rank_score, reason, c_i, m_i))

    changed_ci: set[int] = set()
    for _, reason, c_i, m_i in sorted(near_pairs, key=lambda x: (-x[0], x[2], x[3])):
        if c_i in changed_ci or m_i in used_mention_indices:
            continue
        changed_ci.add(c_i)
        used_mention_indices.add(m_i)
        it = comparable_items[c_i][1]
        f = it["fact"]
        m = draft_mentions[m_i]
        d_val = m.normalised
        if f.get("kind") == "amount":
            d_val = _clean_amount_key(m.normalised)
        elif f.get("kind") == "law":
            d_val = m.normalised
        report_by_key[(it["file_id"], str(f.get("id")))] = {
            "file_id": it["file_id"],
            "fact_id": str(f.get("id")),
            "importance": str(f.get("importance") or "important"),
            "status": "changed",
            "in_draft": m.in_draft,
            "draft_value": d_val,
            "why": reason,
        }

    # Pass C: Recover still-unmatched facts sharing a claimed exact mention with clear context overlap
    # (only runs AFTER Pass B so genuine corrupted siblings are caught as `changed` first!)
    best_shared_exact: Dict[int, Tuple[float, int]] = {}
    for c_score, c_i, m_i in exact_pairs:
        if c_i in matched_ci or c_i in changed_ci or c_score < 2.0:
            continue
        prev = best_shared_exact.get(c_i)
        if prev is None or c_score > prev[0]:
            best_shared_exact[c_i] = (c_score, m_i)
    for c_i, (_, m_i) in best_shared_exact.items():
        matched_ci.add(c_i)
        it = comparable_items[c_i][1]
        f = it["fact"]
        m = draft_mentions[m_i]
        report_by_key[(it["file_id"], str(f.get("id")))] = {
            "file_id": it["file_id"],
            "fact_id": str(f.get("id")),
            "importance": str(f.get("importance") or "important"),
            "status": "present",
            "in_draft": m.in_draft,
            "draft_value": str(f.get("normalised") or m.normalised),
        }

    # Any still-unmatched comparable fact is `missing`
    for c_i, (_, it, _, _, _) in enumerate(comparable_items):
        if c_i in matched_ci or c_i in changed_ci:
            continue
        f = it["fact"]
        report_by_key[(it["file_id"], str(f.get("id")))] = {
            "file_id": it["file_id"],
            "fact_id": str(f.get("id")),
            "importance": str(f.get("importance") or "important"),
            "status": "missing",
            "in_draft": None,
            "draft_value": None,
        }

    # Step 5: Build ordered `facts` matching exact sheet order
    facts_out: List[Dict[str, Any]] = [
        report_by_key[(it["file_id"], str(it["fact"].get("id") or ""))]
        for it in flat_items
    ]

    # Step 6: `unsourced` for unclaimed draft mentions NOT in sheets, NOT in typed_by_lawyer, and NOT already reported as `changed`
    s_dates, s_amts, s_nums, s_laws = _build_sheet_source_pools(sheets, typed)
    s_num_parts: Dict[str, List[str]] = {}
    for sn in s_nums:
        sp_p, sp_c = (sn.rsplit(" ", 1)[0], sn.rsplit(" ", 1)[1]) if " " in sn else ("", sn)
        s_num_parts.setdefault(sp_c, []).append(sp_p)
    changed_dates: set[str] = set()
    changed_amts: set[str] = set()
    changed_nums: set[str] = set()
    changed_laws: set[str] = set()
    for rec in report_by_key.values():
        if rec.get("status") != "changed" or not rec.get("draft_value"):
            continue
        dv = str(rec["draft_value"])
        changed_dates.add(dv)
        changed_amts.add(_clean_amount_key(dv))
        nk_c = number_core_key(dv)
        if nk_c:
            changed_nums.add(nk_c)
        changed_laws.add(law_canonical_key(dv))

    unsourced_out: List[Dict[str, Any]] = []
    seen_unsourced: set[Tuple[str, str]] = set()
    for m_i, m in enumerate(draft_mentions):
        if m_i in used_mention_indices:
            continue
        if m.kind == "deadline":
            continue
        u_kind = "date" if m.kind == "event" else m.kind
        norm_u = m.normalised
        if u_kind == "date" and (norm_u in s_dates or norm_u in changed_dates):
            continue
        if u_kind == "amount":
            ak = _clean_amount_key(norm_u)
            if ak in s_amts or ak in changed_amts:
                continue
            norm_u = ak
        if u_kind == "number":
            nk = number_core_key(norm_u)
            if nk in s_nums or nk in changed_nums:
                continue
            if any(_num_tokens_equivalent(nk, sn) for sn in s_nums) or any(_num_tokens_equivalent(nk, cn) for cn in changed_nums):
                continue
            np_pref, np_core = (nk.rsplit(" ", 1)[0], nk.rsplit(" ", 1)[1]) if " " in nk else ("", nk)
            if np_core in s_num_parts and any(not np_pref or not sp or _compatible_num_prefixes(np_pref, sp) for sp in s_num_parts[np_core]):
                continue
            if re.fullmatch(r"\d{1,3}", nk):
                continue
        if u_kind == "law":
            lk = law_canonical_key(norm_u)
            if lk in s_laws or lk in changed_laws:
                continue

        dedup_k = (u_kind, squash_text(norm_u))
        if dedup_k in seen_unsourced:
            continue
        seen_unsourced.add(dedup_k)
        unsourced_out.append(
            {
                "kind": u_kind,
                "in_draft": m.in_draft,
                "normalised": norm_u,
                "near": None,
                "why": "in no sheet and not typed",
            }
        )

    return {
        "draft_id": draft_id,
        "facts": facts_out,
        "unsourced": unsourced_out,
        "checked": {
            "facts_checked": len(facts_out),
            "seconds": 0.0,
        },
    }

