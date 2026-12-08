"""Shared text helpers for the checker and the scorer (standard library only)."""
from __future__ import annotations

import re
import unicodedata
from typing import List, Optional, Set

_DEV = str.maketrans("०१२३४५६७८९", "0123456789")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                         "−": "-", " ": " "})
PAGE_LINE = re.compile(r"^=== Page (\d+)(?::[^\n]*)? ===$", re.M)


def flat(s: Optional[str]) -> str:
    """Lower case, one space, plain quotes and dashes, Devanagari digits as digits."""
    s = unicodedata.normalize("NFC", s or "").translate(_QUOTES).translate(_DEV)
    return re.sub(r"\s+", " ", s).strip().lower()


def squash(s: Optional[str]) -> str:
    """flat() without any spaces: line breaks inside words in scans must not hide a quote."""
    return flat(s).replace(" ", "")


def quote_in(text: str, quote: str) -> bool:
    q = squash(quote)
    return bool(q) and q in squash(text)


def value_in_quote(value: str, quote: str) -> bool:
    v = squash(value)
    return bool(v) and v in squash(quote)


def page_texts(text: str) -> dict:
    """{page number: text} for a file with page lines; {} for one without."""
    heads = list(PAGE_LINE.finditer(text or ""))
    out = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        out[int(m.group(1))] = text[m.end():end]
    return out


def pages_of_quote(text: str, quote: str) -> List[int]:
    q = squash(quote)
    return [n for n, t in page_texts(text).items() if q and q in squash(t)]


_STOP = set("the a an of and or to in on at by for with from as is was be by no nos s r v vs versus shri smt sri mr mrs ms "
            "m/s dr late through its his her their this that which who".split())


def words(s: str) -> Set[str]:
    return {w for w in re.findall(r"[a-z0-9ऀ-ॿ]+", flat(s)) if len(w) > 1 and w not in _STOP}


def cover(key: str, got: str) -> float:
    """Share of the key's words found in got."""
    k = words(key)
    return len(k & words(got)) / len(k) if k else 0.0


_ACTS = [("bharatiya nagarik suraksha sanhita", "bnss"), ("bharatiya nyaya sanhita", "bns"), ("bharatiya sakshya adhiniyam", "bsa"),
         ("indian penal code", "ipc"), ("penal code", "ipc"), ("code of criminal procedure", "crpc"),
         ("criminal procedure code", "crpc"), ("cr.p.c.", "crpc"), ("cr.p.c", "crpc"), ("code of civil procedure", "cpc"),
         ("c.p.c.", "cpc"), ("c.p.c", "cpc"), ("negotiable instruments act", "ni"), ("n.i. act", "ni"), ("n.i.act", "ni"),
         ("ni act", "ni"), ("dowry prohibition act", "dpa"), ("d.p. act", "dpa"), ("dp act", "dpa"),
         ("indian evidence act", "iea"), ("evidence act", "iea"), ("constitution of india", "constitution"),
         ("central motor vehicles rules", "cmvr"), ("motor vehicles act", "mva"), ("m.v. act", "mva"), ("mv act", "mva"),
         ("specific relief act", "sra"), ("transfer of property act", "tpa"), ("t.p. act", "tpa"), ("limitation act", "lima"),
         ("indian contract act", "ica"), ("contract act", "ica"), ("registration act", "rega"), ("hindu marriage act", "hma"),
         ("hindu succession act", "hsa"), ("arbitration and conciliation act", "aca"), ("indian stamp act", "isa"), ("punjab registration of money lenders act", "prmla")]
_ACT_KEYS = {"ipc", "crpc", "cpc", "ni", "dpa", "iea", "bns", "bnss", "bsa", "constitution", "cmvr", "mva", "sra", "tpa",
             "lima", "ica", "rega", "hma", "hsa", "aca", "isa", "prmla"}
_REPORTER = re.compile(r"\b(scc|air|insc|scr|supp|scale|online)\b")


def _roman(r: str) -> int:
    v = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
    total = 0
    for a, b in zip(r, r[1:] + " "):
        total += -v[a] if b != " " and v[b] > v[a] else v[a]
    return total


def _law(s: str) -> str:
    """A provision as act + provision, however written ('Section 498-A IPC' = 'IPC 498A' = 'ipc498a');
    a reported judgment as its citation's letters and digits ('(2013) 3 SCC 330' = '20133scc330')."""
    if _REPORTER.search(s):
        return re.sub(r"[^a-z0-9]", "", s)
    for long, short in _ACTS:
        s = s.replace(long, f" {short} ")
    s = re.sub(r"\b(18|19|20)\d{2}\b", " ", s)
    s = re.sub(r"\border\b", " o", s); s = re.sub(r"\brule\b", " r", s)
    s = re.sub(r"\bo\s*([ivxlc]+)\b", lambda m: " o" + str(_roman(m.group(1))), s)
    s = re.sub(r"\b(sections?|secs?|s|u/s|r/w|read|with|of|the|act|articles?|art|clause|sub-section)\b\.?", " ", s)
    toks = re.findall(r"[a-z0-9()]+", s)
    act = next((t for t in toks if t in _ACT_KEYS), "")
    rest = "".join(t for t in toks if t != act).replace("(", "").replace(")", "")
    return act + rest


def _number(s: str) -> str:
    """An identifier compared on its numbers and the letters joined to them ('FIR No. 227 of 2016' = '227/2016')."""
    s = re.sub(r"(\d)\s*(?:/|OF|-)\s*(\d)", r"\1/\2", s.upper().replace("NO.", " "))
    return " ".join(t.strip("-/") for t in re.findall(r"[A-Z0-9][A-Z0-9/\-]*", s) if re.search(r"\d", t))


def norm_value(kind: str, v: str) -> str:
    """The form two normalised values are compared in."""
    s = flat(str(v or ""))
    if kind == "amount":
        m = re.fullmatch(r"([a-z]{3} )?([0-9]+)(?:\.0+)?", s.replace(",", ""))
        if m:
            return (m.group(1) or "") + str(int(m.group(2)))
        return s.replace(",", "")
    if kind == "number":
        return _number(s)
    if kind == "law":
        return _law(s)
    return s
