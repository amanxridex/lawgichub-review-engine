from __future__ import annotations

import json
import os
import tempfile

from adjudicate_flagged_pairs import apply_flagged_adjudications
from apply_phase9_adjudication import run_adjudication as apply_phase9_run
from audit_investigations import build_conflict_review, build_high_risk_pair_review
from audit_sample import run_audit
from build_income_tax_map import build_income_tax_map
from build_provision_inventory import build_inventories
from check_coverage import DEFAULT_AUDIT_DIR, DEFAULT_MAP_PATH, verify_map_coverage
from final_resolve_unconfirmed import build_unconfirmed_queue, resolve_all_unconfirmed
from prepare_sources import prepare_standalone_sources
from resolve_unconfirmed import resolve_all_unconfirmed as resolve_legacy_unconfirmed
from sources_io import DEFAULT_SOURCES_DIR

NONEXISTENT_SQLITE = "__nonexistent_extract_for_offline_test__.sqlite"


from pathlib import Path
import subprocess
import sys
import shutil
from release_map import read, write, replay, compare, require, digest

def _build(tmp_root, sources_dir):
    tmp_audit = os.path.join(tmp_root, "audit")
    tmp_map = os.path.join(tmp_root, "income_tax_2025.json")
    tmp_queue = os.path.join(tmp_audit, "final_unconfirmed_queue.json")
    tmp_prog = os.path.join(tmp_audit, "final_repair_progress.json")
    os.makedirs(tmp_audit, exist_ok=True)
    with open(tmp_prog, "w", encoding="utf-8") as fh:
        json.dump({"phases": {}}, fh)

    # 1. Rebuild statutory inventories cleanly without extract.sqlite
    build_inventories(db_path=NONEXISTENT_SQLITE, sources_dir=sources_dir, audit_dir=tmp_audit)

    build_income_tax_map(db_path=NONEXISTENT_SQLITE, sources_dir=sources_dir, out_path=tmp_map, audit_dir=tmp_audit)
    resolve_legacy_unconfirmed(map_path=tmp_map, backup_map_path="", audit_dir=tmp_audit, db_path=NONEXISTENT_SQLITE, sources_dir=sources_dir)
    build_high_risk_pair_review(map_path=tmp_map, db_path=NONEXISTENT_SQLITE, sources_dir=sources_dir, audit_dir=tmp_audit)
    apply_phase9_run(map_path=tmp_map, db_path=NONEXISTENT_SQLITE, sources_dir=sources_dir, audit_dir=tmp_audit)
    apply_flagged_adjudications(map_path=tmp_map, audit_dir=tmp_audit, write_outputs=True)
    build_unconfirmed_queue(map_path=tmp_map, audit_dir=tmp_audit, out_path=tmp_queue)
    resolve_all_unconfirmed(
        map_path=tmp_map,
        queue_path=tmp_queue,
        audit_dir=tmp_audit,
        db_path=NONEXISTENT_SQLITE,
        sources_dir=sources_dir,
        progress_path=tmp_prog,
        write_outputs=True,
    )
    base = read(tmp_map)
    ledger = read(Path(__file__).resolve().parents[1]/"decisions"/"release_delta.json")
    production = replay(base,ledger)
    write(tmp_map,production)
    build_conflict_review(map_path=tmp_map, audit_dir=tmp_audit)
    run_audit(
        map_path=tmp_map,
        db_path=NONEXISTENT_SQLITE,
        sources_dir=sources_dir,
        audit_dir=tmp_audit,
        sample_size=len(production["pairs"]),
        seed=20261215,
        json_out=os.path.join(tmp_audit, "accuracy_audit.json"),
        md_out=os.path.join(tmp_audit, "accuracy_audit.md"),
    )
    report = read(Path(tmp_audit)/"accuracy_audit.json")
    require(len(report["audited_pairs"])==len(production["pairs"]), "Partial production audit")
    cov = verify_map_coverage(
        map_path=tmp_map,
        db_path=NONEXISTENT_SQLITE,
        sources_dir=sources_dir,
        audit_dir=tmp_audit,
        strict_granular=True,
    )


    return {"audited_pairs":len(report["audited_pairs"]),"base_pairs":len(base["pairs"]),"release_decision_ledger_used":True, "replayed_pairs":cov["pairs"],
            "accounting":cov["granular_metrics"],"canonical_sha256":digest(production)}


def verify_reproducibility(map_path=DEFAULT_MAP_PATH,sources_dir=DEFAULT_SOURCES_DIR,
                           audit_dir=DEFAULT_AUDIT_DIR,export=None):
    """Rebuild in a clean tree. The shipped map is read only after generation succeeds."""
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)/"project-4"
        here=Path(__file__).resolve().parent
        shutil.copytree(here,root/"code",ignore=shutil.ignore_patterns("__pycache__","*.pyc","tests","probe.py","second_probe.py"))
        shutil.copytree(sources_dir,root/"sources")
        shutil.copytree(here.parent/"decisions",root/"decisions")
        dest=root/"built"
        env=dict(os.environ,PYTHONHASHSEED="0",PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1")
        env.pop("PYTHONPATH",None)
        subprocess.run([sys.executable,"-B","code/verify_reproducibility.py","--worker"],
                       cwd=root,env=env,check=True)
        stats=read(dest/"verification.json")
        for yr in (1961,2025):
            name=f"inventory_{yr}.json"
            def inv(folder):
                return [(x["id"],x["text_hash"]) for x in read(Path(folder)/name)["items"]]
            require(inv(audit_dir)==inv(dest/"audit"),f"{yr} inventory mismatch")
        actual=read(dest/"income_tax_2025.json")
        compare(read(map_path),actual)
        require(digest(actual)==stats["canonical_sha256"],"Mismatch in exported content")
        if export:
            require(not Path(export).exists(),"Export already exists")
            write(export,actual)
        return dict(stats,production_exact_match=True,inventory_ids_and_text_hashes_match=True)

if __name__=="__main__":
    if sys.argv[1:]==["--worker"]:
        require(os.environ.get("PYTHONHASHSEED")=="0","Use the pinned hash seed")
        prepare_standalone_sources(sources_dir=DEFAULT_SOURCES_DIR,verify_only=True)
        dest=Path("built")
        dest.mkdir(exist_ok=False)
        stats=_build(str(dest.resolve()),DEFAULT_SOURCES_DIR)
        write(dest/"verification.json",stats)
    else:
        import argparse
        p=argparse.ArgumentParser()
        p.add_argument("--export",help="New file for the verified reconstructed map")
        args=p.parse_args()
        print(json.dumps(verify_reproducibility(export=args.export),indent=2))
