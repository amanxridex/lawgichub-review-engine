"""Offline end-to-end structural, edge-case & key-scored verification across all 105 files in corpus_100."""
from __future__ import annotations

import json
import re
import sys
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fact_reader.llm import OpenRouterClient
from fact_reader.normalise import extract_mentions, flat_text
from fact_reader.reader import read
from trial_kit import score as S
from trial_kit import validate as V


def _smart_mock_extractor(file_obj: dict):
    """Simulates a truthful LLM extracting facts strictly present inside the prompt slice."""

    def _call(payload, timeout):
        sys_p = payload["messages"][0]["content"]
        user_p = payload["messages"][1]["content"]
        if "EXTRACTED FACTS" in user_p:
            # Extract cross-document contradictions from compact lines safely
            lines = user_p.splitlines()
            facts_meta = []
            for ln in lines:
                m = re.match(r"^\[(f\d+)\s*\|\s*(\w+)\s*\|\s*p\.([^|]+)\s*\|\s*([^|]+)\s*\|\s*(.+)\]$", ln.strip())
                if m:
                    facts_meta.append({"id": m.group(1), "kind": m.group(2), "norm": m.group(4).strip(), "about": m.group(5).strip()})
            confs = []
            dates_f = [x for x in facts_meta if x["kind"] == "event"]
            amts_f = [x for x in facts_meta if x["kind"] == "amount" and x["norm"].isdigit()]
            if len({x["norm"] for x in amts_f}) >= 2:
                vals = {}
                for x in amts_f:
                    vals.setdefault(x["norm"], x["id"])
                ids = list(vals.values())[:2]
                confs.append({"facts": ids, "about": "Differing monetary amounts stated across pages"})
            if len({x["norm"] for x in dates_f}) >= 2:
                mid_or_conf = [x["id"] for x in dates_f]
                if len(mid_or_conf) >= 2:
                    confs.append({"facts": [mid_or_conf[-2], mid_or_conf[-1]], "about": "Conflicting dates recorded"})
            return {
                "choices": [{"message": {"content": json.dumps({"what_it_is": f"Legal file {file_obj['file_id']}", "conflicts": confs})}}],
                "usage": {"prompt_tokens": 300, "completion_tokens": 120, "cost": 0.0002},
            }

        # Chunk extraction: parse `=== Page N ===` segments (or full doc) cleanly
        body = user_p.split("\nTEXT:\n", 1)[1] if "\nTEXT:\n" in user_p else user_p
        hdr_re = re.compile(r"^=== Page (\d+) ===$", re.M)
        heads = list(hdr_re.finditer(body))
        segs = []
        if heads:
            for i, m in enumerate(heads):
                end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
                segs.append((int(m.group(1)), body[m.end():end]))
        else:
            segs.append((None, body))

        facts = []
        tables = []
        for pg, seg in segs:
            for m in extract_mentions(seg):
                # Skip precedent-only lines
                q_line = next((ln for ln in seg.splitlines() if m.in_draft in ln), m.in_draft)[:240]
                if "Note cited precedent only:" in q_line:
                    continue
                if re.search(r"Mobile|Contact Helpline|Pin|Contact:", q_line, re.I) and m.kind == "number":
                    continue
                if len(q_line.strip()) < 4:
                    continue
                facts.append(
                    {
                        "kind": m.kind,
                        "value": m.in_draft,
                        "normalised": m.normalised,
                        "about": q_line.strip()[:120],
                        "page": pg,
                        "quote": q_line.strip(),
                        "importance": "critical" if pg in (1, file_obj.get("pages")) or pg is None else "important",
                        "sure": 95,
                    }
                )
            # Detect parties introduced explicitly in synthetic files
            for pm in re.finditer(r"(?:Shri\s+|To:\s*|Party 1:\s*Shri\s+|Party 2:\s*|vs\s+|First Party|शिकायतकर्ता:\s*|अभियुक्त:\s*|between\s+)([A-Z][A-Za-z0-9.\s&/-]{3,45}?)(?=\s+(?:vs|First|Second|\.|।|regarding|to\b)|\n|$|\.)", seg):
                val = pm.group(1).strip(" .।,")
                if len(val) >= 4:
                    q_line = pm.group(0)[:200]
                    facts.append(
                        {
                            "kind": "party",
                            "value": val,
                            "normalised": re.sub(r"^(?:M/s\s+|Shri\s+)", "", val).strip(),
                            "about": "Named party in document",
                            "page": pg,
                            "quote": q_line,
                            "importance": "critical",
                            "sure": 96,
                        }
                    )
            if "Computation Table:" in seg:
                amts = [m.normalised for m in extract_mentions(seg) if m.kind == "amount"]
                if amts:
                    tables.append({"what": "Computation / schedule", "pages": [pg] if pg else [], "columns": ["amount"], "rows": [{"page": pg, "cells": [a], "sure": 95} for a in amts]})
        return {
            "choices": [{"message": {"content": json.dumps({"facts": facts[:25], "tables": tables}, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 800, "completion_tokens": 350, "cost": 0.0005},
        }

    return _call


class TestCorpus105Offline(unittest.TestCase):
    def test_all_105_corpus_files_validate_and_keyed_score(self) -> None:
        from build_corpus_100 import build_corpus

        fixtures = TemporaryDirectory(prefix="project2-corpus-")
        self.addCleanup(fixtures.cleanup)
        corpus_dir = Path(fixtures.name)
        manifest = build_corpus(corpus_dir)
        self.assertGreaterEqual(len(manifest), 100)
        over50 = sum(1 for m in manifest if (m["pages"] or 0) > 50)
        self.assertGreaterEqual(over50, len(manifest) / 3.0)

        errs_total = 0
        keyed_scores = []
        for m in manifest:
            fid = m["file_id"]
            fobj = json.loads((corpus_dir / fid / "file.json").read_text(encoding="utf-8"))
            sheet = read(fobj, client=OpenRouterClient(api_key="mock", transport=_smart_mock_extractor(fobj)))
            errs = V.validate_sheet(fobj, sheet)
            if errs:
                print("VAL ERR on", fid, errs[:5])
            errs_total += len(errs)

            kp = corpus_dir / fid / "key.json"
            if kp.exists():
                kobj = json.loads(kp.read_text(encoding="utf-8"))
                if kobj["facts"]:
                    sc = S.score_sheet(fobj, kobj, sheet)
                    keyed_scores.append(sc)
                else:
                    self.assertEqual(sheet["unreadable_pages"], kobj["unreadable_pages"])
                    self.assertTrue(sheet["could_not_read"])

        self.assertEqual(errs_total, 0)
        inv = sum(s["invented"] for s in keyed_scores)
        wrg = sum(s["wrong"] for s in keyed_scores)
        jnk = sum(s["junk"] for s in keyed_scores)
        mean_find = sum(s["find_rate"] for s in keyed_scores) / len(keyed_scores)
        print(
            f"\n[105-FILE CORPUS MOCK CHECK]: valid={len(manifest)}/{len(manifest)} | keyed_nonempty={len(keyed_scores)} | "
            f"mean_find_rate={mean_find:.3f} | invented={inv} | wrong={wrg} | junk={jnk}"
        )
        self.assertEqual((inv, wrg, jnk), (0, 0, 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
