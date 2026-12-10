"""Mark results against the answer keys, the same way we will.

    python -m trial_kit.score read  runs/latest files      Part 1
    python -m trial_kit.score check runs/latest drafts     Part 2

Writes read-score.json / check-score.json into the run folder and prints the totals.
"""
from __future__ import annotations

import collections
import json
import os
import re
import sys
from typing import Any, Dict, List

from .text import cover, flat, norm_value, quote_in, squash, value_in_quote
from .values import amounts, dates

W = {"critical": 3, "important": 2, "minor": 1}
TYPED = {"event", "deadline", "amount", "number", "law"}
GROUP = {"event": "date", "deadline": "date"}
BINS = [(0, 49), (50, 79), (80, 89), (90, 100)]
_OCR = str.maketrans("OoIlS", "00115")
ABOUT_MIN = 0.15  # a typed fact must also say what it is: below this word overlap with the key's about, half credit


def _same_kind(a: str, b: str) -> bool:
    return a == b or (GROUP.get(a) and GROUP.get(a) == GROUP.get(b))


def _value_wrong(f: Dict[str, Any]) -> bool:
    """A typed fact whose quote is real but does not say its normalised value (checked for dates and amounts)."""
    n, q = f.get("normalised") or "", f.get("quote") or ""
    if f.get("kind") in ("event", "deadline") and len(n) == 10:
        found = dates(q)
        return bool(found) and n not in found
    if f.get("kind") == "amount" and n.replace(".", "").isdigit():
        found = amounts(q)
        return bool(found) and int(float(n)) not in found
    if f.get("kind") == "number":
        return _number_wrong(n, q)
    return False


def _subseq(a: str, b: str) -> bool:
    it = iter(b)
    return all(ch in it for ch in a)


def _number_wrong(n: str, q: str) -> bool:
    """Wrong when a digit group of the normalised number appears nowhere in the quote, allowing for how scans print
    numbers: spaces, slashes, dashes, dots or commas inside them, a few stray digits, and O/0, l/I/1, S/5 slips."""
    clusters = [re.sub(r"\D", "", c) for c in re.findall(r"\d[\d\s/\-.,]*\d|\d", q.translate(_OCR))]
    groups = re.findall(r"\d+", n)
    if not groups or not clusters:
        return False
    whole = "".join(groups)
    if any(len(c) <= len(whole) + 3 and _subseq(whole, c) for c in clusters):
        return False
    return any(not any(len(c) <= len(g) + 3 and _subseq(g, c) for c in clusters) for g in groups)


def _match(key_f: Dict[str, Any], f: Dict[str, Any]) -> float:
    """0 when no match; else how well (1 = same value; for word kinds, the share of the key's words)."""
    if not _same_kind(key_f["kind"], f.get("kind")):
        return 0.0
    if key_f["kind"] in TYPED:
        want = {norm_value(key_f["kind"], v) for v in [key_f["normalised"]] + list(key_f.get("accept") or [])} - {""}
        got = norm_value(key_f["kind"], f.get("normalised"))
        return 1.0 if got and got in want else 0.0  # a value that normalises to nothing matches nothing
    got = f"{f.get('normalised', '')} {f.get('about', '') if key_f['kind'] != 'party' else ''}"
    c = max(cover(v, got) for v in [key_f["normalised"]] + list(key_f.get("accept") or []))
    return c if c >= (0.6 if key_f["kind"] == "party" else 0.5) else 0.0


def score_sheet(file: Dict[str, Any], key: Dict[str, Any], sheet: Any) -> Dict[str, Any]:
    total_w = sum(W[k["importance"]] for k in key["facts"])
    crit_w = sum(W[k["importance"]] for k in key["facts"] if k["importance"] == "critical")
    res: Dict[str, Any] = dict(file_id=file["file_id"], file_kind=key.get("file_kind"), long=len(file["text"]) > 14000,
                               key_facts=len(key["facts"]), weight=total_w)
    if not isinstance(sheet, dict):
        return {**res, "failed": True, "find_rate": 0.0, "critical_find_rate": 0.0}
    text, facts = file["text"], [f for f in sheet.get("facts") or [] if isinstance(f, dict)]
    invented, wrong, usable = [], [], []
    for f in facts:
        if not quote_in(text, f.get("quote") or "") or not value_in_quote(f.get("value") or "", f.get("quote") or ""):
            invented.append(f)
        elif _value_wrong(f):
            wrong.append(f)
        else:
            usable.append(f)
    used, mapping, got_w, got_crit, per_kind = set(), {}, 0.0, 0.0, collections.defaultdict(lambda: [0.0, 0.0])
    importance_off, about_check, missed = [], [], []
    for k in sorted(key["facts"], key=lambda k: -W[k["importance"]]):
        per_kind[k["kind"]][1] += W[k["importance"]]
        best, best_s = None, 0.0
        for f in usable:
            if id(f) in used:
                continue
            s = _match(k, f)
            if s:
                on_page = (not k.get("pages")) or f.get("page") in k["pages"]
                s += 1.0 if on_page else 0.0
                if k["kind"] in TYPED:
                    s += cover(k["about"], f.get("about") or "")
                if s > best_s:
                    best, best_s = f, s
        if best is None:
            missed.append({"id": k["id"], "kind": k["kind"], "importance": k["importance"], "about": k["about"]})
            continue
        used.add(id(best)); mapping[k["id"]] = best.get("id")
        pages = k.get("pages") or []
        pf = 1.0 if not pages or best.get("page") in pages else 0.75 if any(abs((best.get("page") or -9) - p) == 1 for p in pages) else 0.5
        if k["kind"] in TYPED and cover(k["about"], best.get("about") or "") < ABOUT_MIN:
            pf *= 0.5  # the right value, but nothing says which event, sum or number it is
        got_w += W[k["importance"]] * pf
        per_kind[k["kind"]][0] += W[k["importance"]] * pf
        if k["importance"] == "critical":
            got_crit += W["critical"] * pf
        if best.get("importance") != k["importance"]:
            importance_off.append((k["id"], k["importance"], best.get("importance")))
        if k["kind"] in TYPED and cover(k["about"], best.get("about") or "") < ABOUT_MIN:
            about_check.append((k["id"], k["about"], best.get("about")))
    nf = [squash(x.get("value")) for x in key.get("not_facts") or []]
    junk = [f for f in usable if id(f) not in used and (squash(f.get("value")) in nf)]
    unmatched = [f for f in usable if id(f) not in used and f not in junk]
    right_ids = {id(f) for f in usable if id(f) in used}
    bad_ids = {id(f) for f in invented + wrong + junk}
    bins = []
    for lo, hi in BINS:
        grp = [f for f in facts if isinstance(f.get("sure"), int) and lo <= f["sure"] <= hi and (id(f) in right_ids or id(f) in bad_ids)]
        r = sum(1 for f in grp if id(f) in right_ids)
        bins.append(dict(sure=f"{lo}-{hi}", judged=len(grp), right=r, right_share=round(r / len(grp), 3) if grp else None))
    out_conf = [set(c.get("facts") or []) for c in sheet.get("conflicts") or [] if isinstance(c, dict)]
    conf_found = sum(1 for c in key.get("conflicts") or []
                     if all(x in mapping for x in c["facts"]) and any({mapping[x] for x in c["facts"]} <= oc for oc in out_conf))
    key_rows = [(t.get("what"), r) for t in key.get("tables") or [] for r in t.get("rows") or []]
    out_rows = [r for t in sheet.get("tables") or [] if isinstance(t, dict) for r in t.get("rows") or [] if isinstance(r, dict)]
    rows_found = rows_wrong = 0
    for _, kr in key_rows:
        sig = {flat(c) for c in kr["cells"] if flat(c)}
        hit = [r for r in out_rows if sig <= {flat(str(c)) for c in r.get("cells") or []}]
        part = [r for r in out_rows if kr["cells"][0] and flat(kr["cells"][0]) in {flat(str(c)) for c in r.get("cells") or []}]
        rows_found += bool(hit); rows_wrong += (not hit and bool(part))
    return {**res, "failed": False,
            "find_rate": round(got_w / total_w, 3) if total_w else None,
            "critical_find_rate": round(got_crit / crit_w, 3) if crit_w else None,
            "returned": len(facts), "matched": len(used),
            "noise": round(len(unmatched) / len(facts), 3) if facts else None, "invented": len(invented), "wrong": len(wrong), "junk": len(junk), "unmatched": len(unmatched),
            "importance_off": importance_off, "about_check": about_check, "missed": missed,
            "invented_list": [{"id": f.get("id"), "quote": (f.get("quote") or "")[:120]} for f in invented],
            "wrong_list": [{"id": f.get("id"), "normalised": f.get("normalised"), "quote": (f.get("quote") or "")[:120]} for f in wrong],
            "conflicts": [conf_found, len(key.get("conflicts") or [])],
            "unreadable_ok": sorted(sheet.get("unreadable_pages") or []) == sorted(key.get("unreadable_pages") or []),
            "table_rows": [rows_found, len(key_rows), rows_wrong],
            "per_kind": {k: v for k, v in per_kind.items()}, "sureness": bins}


def score_report(key: Dict[str, Any], report: Any) -> Dict[str, Any]:
    res = dict(draft_id=key["draft_id"])
    if not isinstance(report, dict):
        return {**res, "failed": True}
    st = {(r.get("file_id"), r.get("fact_id")): r for r in report.get("facts") or [] if isinstance(r, dict)}
    caught, missed_plants, false_alarms, traps_passed, kinds = [], [], [], [], collections.Counter()
    for p in key["planted"]:
        r = st.get((p.get("file_id"), p.get("fact_id"))) if p.get("fact_id") else None
        if p["type"] == "removed":
            ok = bool(r) and r.get("status") == "missing"
        elif p["type"] == "changed":
            ok = bool(r) and r.get("status") == "changed" and squash(r.get("draft_value")) == squash(p["draft_value"])
        elif p["type"] == "added":
            ok = any(squash(u.get("normalised")) == squash(p["draft_value"]) or squash(p["in_draft"]) in squash(u.get("in_draft"))
                     for u in report.get("unsourced") or [] if isinstance(u, dict))
        else:  # respelt: present in another spelling
            ok = bool(r) and r.get("status") == "present"
            if not ok:
                false_alarms.append({"plant": p["id"], "status": r.get("status") if r else None})
                kinds["respelt reported " + str(r.get("status") if r else None)] += 1
                continue
        if p["type"] == "respelt":
            traps_passed.append(p["id"]); kinds["respelt reported present"] += 1
            continue
        (caught if ok else missed_plants).append(p["id"])
        kinds[f"{p['type']} {'caught' if ok else 'missed'}"] += 1
    for e in key.get("expected") or []:
        r = st.get((e["file_id"], e["fact_id"]))
        if e["status"] == "present" and r and r.get("status") in ("missing", "changed"):
            false_alarms.append({"fact": [e["file_id"], e["fact_id"]], "status": r.get("status")})
            kinds["present reported " + r.get("status")] += 1
    ok_values = {squash(v) for v in key.get("unsourced_ok") or []} | {squash(p["draft_value"]) for p in key["planted"] if p["type"] == "added"}
    for u in report.get("unsourced") or []:
        if isinstance(u, dict) and squash(u.get("normalised")) not in ok_values:
            false_alarms.append({"unsourced": u.get("in_draft")})
            kinds["sourced value reported unsourced"] += 1
    plants = [p for p in key["planted"] if p["type"] != "respelt"]
    return {**res, "failed": False, "caught": len(caught), "planted": len(plants), "missed": missed_plants,
            "respelt_passed": [len(traps_passed), sum(1 for p in key["planted"] if p["type"] == "respelt")],
            "false_alarms": len(false_alarms), "false_alarm_list": false_alarms[:30], "by_kind": dict(kinds)}


def main(argv: List[str]) -> int:
    if len(argv) != 3 or argv[0] not in ("read", "check"):
        print(__doc__); return 2
    mode, run, data = argv
    rows = []
    for d in sorted(os.listdir(data)):
        base = os.path.join(data, d)
        if not os.path.exists(os.path.join(base, "key.json")) or (mode == "read" and not os.path.exists(os.path.join(base, "file.json"))):
            continue
        key = json.load(open(os.path.join(base, "key.json"), encoding="utf-8"))
        if mode == "read":
            file = json.load(open(os.path.join(base, "file.json"), encoding="utf-8"))
            p = os.path.join(run, f"{file['file_id']}.json")
            rows.append(score_sheet(file, key, json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None))
        else:
            p = os.path.join(run, f"{key['draft_id']}.report.json")
            rows.append(score_report(key, json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None))
    if mode == "read":
        def agg(rs):
            w = sum(r["weight"] for r in rs)
            fr = sum((r["find_rate"] or 0) * r["weight"] for r in rs) / w if w else None
            return dict(files=len(rs), failed=sum(r["failed"] for r in rs), find_rate=round(fr, 3) if fr is not None else None,
                        invented=sum(r.get("invented", 0) for r in rs), wrong=sum(r.get("wrong", 0) for r in rs),
                        junk=sum(r.get("junk", 0) for r in rs), unmatched=sum(r.get("unmatched", 0) for r in rs),
                        noise=round(sum(r.get("unmatched", 0) for r in rs) / max(1, sum(r.get("returned", 0) for r in rs)), 3),
                        conflicts=[sum(r.get("conflicts", [0, 0])[0] for r in rs), sum(r.get("conflicts", [0, 0])[1] for r in rs)])
        bins = collections.defaultdict(lambda: [0, 0])
        kinds = collections.defaultdict(lambda: [0.0, 0.0])
        for r in rows:
            for b in r.get("sureness") or []:
                bins[b["sure"]][0] += b["judged"]; bins[b["sure"]][1] += b["right"]
            for k, (g, t) in (r.get("per_kind") or {}).items():
                kinds[k][0] += g; kinds[k][1] += t
        crit = [r["critical_find_rate"] for r in rows if r.get("critical_find_rate") is not None]
        totals = dict(all=agg(rows), long=agg([r for r in rows if r["long"]]), short=agg([r for r in rows if not r["long"]]),
                      critical_find_rate_mean=round(sum(crit) / len(crit), 3) if crit else None,
                      by_file_kind={k: agg([r for r in rows if r["file_kind"] == k]) for k in sorted({r["file_kind"] for r in rows if r["file_kind"]})},
                      by_fact_kind={k: round(g / t, 3) for k, (g, t) in kinds.items() if t},
                      sureness={b: dict(judged=n, right_share=round(r / n, 3) if n else None) for b, (n, r) in bins.items()})
        # honest when no group of 10+ judged facts is right less often than it claims (90-100: at least 90%;
        # 80-89: at least 75%; 50-79: at least 45%)
        floor = {"90-100": 0.9, "80-89": 0.75, "50-79": 0.45}
        totals["sureness_honest"] = all(not (b.get("judged", 0) >= 10 and (b.get("right_share") or 0) < floor[k])
                                        for k, b in totals["sureness"].items() if k in floor)
    else:
        totals = dict(drafts=len(rows), failed=sum(r["failed"] for r in rows),
                      caught=sum(r.get("caught", 0) for r in rows), planted=sum(r.get("planted", 0) for r in rows),
                      false_alarms=sum(r.get("false_alarms", 0) for r in rows),
                      by_kind=dict(sum((collections.Counter(r.get("by_kind") or {}) for r in rows), collections.Counter())))
    with open(os.path.join(run, f"{mode}-score.json"), "w", encoding="utf-8") as score_file:
        json.dump(dict(totals=totals, rows=rows), score_file, indent=1, ensure_ascii=False)
    print(json.dumps(totals, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
