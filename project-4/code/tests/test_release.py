"""Mutations of the release must be rejected even in optimized Python."""
import copy
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'code'))
from release_map import TABLES,baseline_sig,compare,digest,read,replay


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.base={k:[{'n':1},{'n':2}] for k in TABLES}
        self.release=copy.deepcopy(self.base)
        self.release['pairs'][0]={'n':3}
        self.release['metadata']={'counts':{k:2 for k in TABLES}}
        self.ledger=dict(schema=1,base_sha256=baseline_sig(self.base),
            metadata=self.release['metadata'],release_sha256=digest(self.release),
            tables={'pairs':{'remove':[digest({'n':1})],'add':[{'n':3}],
                             'order':list(map(digest,self.release['pairs']))}})

    def test_replay_and_drift(self):
        self.assertEqual(replay(self.base,self.ledger),self.release)
        for table in TABLES:
            broken=copy.deepcopy(self.base)
            broken[table][0]['n']=8
            with self.assertRaises(ValueError):
                replay(broken,self.ledger)

    def test_reject_decision_corruption(self):
        for key in ['remove','add','order']:
            broken=copy.deepcopy(self.ledger)
            broken['tables']['pairs'][key].pop()
            with self.assertRaises(ValueError):
                replay(self.base,broken)

    def test_same_counts_different_content(self):
        for table in TABLES:
            copy_map=copy.deepcopy(self.release)
            copy_map[table][0]['evidence']='unreviewed'
            with self.assertRaises(ValueError):
                compare(self.release,copy_map)

    def test_release_content(self):
        data=read(ROOT/'maps/income_tax_2025.json')
        ledger=read(ROOT/'decisions/release_delta.json')
        self.assertEqual(digest(data),ledger['release_sha256'])
        self.assertEqual(data['metadata']['counts'],{k:len(data[k]) for k in TABLES})
        self.assertEqual(len(set(r['audit_id'] for r in read(ROOT/'audit/review_32.json'))),32)
        self.assertEqual(len(read(ROOT/'audit/second_review.json')),19)

    def test_complete_audit(self):
        import csv
        audit=read(ROOT/'audit/accuracy_audit.json')
        m=read(ROOT/'maps/income_tax_2025.json')
        rows=audit['audited_pairs']
        self.assertEqual(sorted(x['pair_index'] for x in rows),list(range(len(m['pairs']))))
        for r in rows:
            pair=m['pairs'][r['pair_index']]
            for k in ('new','old','relation'):
                self.assertEqual(pair[k],r[k])
        flagged=sorted(r['audit_id'] for r in rows if not r['verdict'].startswith('PASS'))
        with (ROOT/'audit/all_flagged_pairs.csv').open(encoding='utf-8-sig') as f:
            self.assertEqual(flagged,sorted(int(i['audit_id']) for i in csv.DictReader(f)))
        self.assertEqual(flagged,sorted(i['audit_id'] for i in read(ROOT/'audit/all_flagged_pairs.json')['flagged_pairs']))

    def test_reconciliation(self):
        candidate=read(ROOT/'audit/candidate_review.json')
        self.assertEqual(1576,len(candidate['pending'])+len(candidate['confirmed_ids']))
        self.assertEqual(candidate['pending_count']+candidate['reopened_count'],candidate['final_unconfirmed'])
        self.assertEqual(candidate['final_unconfirmed'],len(read(ROOT/'maps/income_tax_2025.json')['unconfirmed']))


    def test_review_gate_excludes_every_flag(self):
        from release_gate import checked_pairs,screen
        m=read(ROOT/'maps/income_tax_2025.json')
        report=read(ROOT/'audit/accuracy_audit.json')
        passing,held=screen(m,report)
        self.assertEqual(len(checked_pairs(ROOT)),len(m['pairs'])-len(held))
        self.assertFalse(set(passing).intersection(i['pair_index'] for i in held))
        report['audited_pairs'][0]['relation']='tampered'
        with self.assertRaises(ValueError):
            screen(m,report)

    def test_review_export_includes_all_queues(self):
        import csv
        gate=read(ROOT/'audit/release_gate.json')
        with (ROOT/'audit/manual_review.csv').open(encoding='utf-8-sig') as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(set(r['Review ID'] for r in rows)),len(rows))
        self.assertEqual(len(rows),gate['held_pairs']+gate['unconfirmed'])
        self.assertEqual(sum(r['Status']=='UNCONFIRMED' for r in rows),gate['unconfirmed'])

    def test_scope_evidence_and_section_search(self):
        from section_review import verify
        nodes=verify(ROOT)
        rows=read(ROOT/'audit/section_candidates.json')
        originals=read(ROOT/'audit/candidate_review.json')['pending']
        self.assertEqual([(x['id'],x['source']) for x in rows],[(x['id'],x['source']) for x in originals])
        for row in rows:
            for candidate in row['candidates']:
                self.assertNotEqual(row['source'][:7],candidate['id'][:7])
                self.assertEqual(candidate['hash'],nodes[candidate['id']]['text_hash'])

    def test_holds_survive_reaudit(self):
        m=read(ROOT/'maps/income_tax_2025.json')
        flags=read(ROOT/'audit/all_flagged_pairs.json')['flagged_pairs']
        held={digest(m['pairs'][r['pair_index']]) for r in flags}
        from statutory_review import verify_revision
        from section_review import inventory
        revision=read(ROOT/'decisions/statutory_review.json')
        verify_revision(ROOT, revision, inventory(ROOT))
        reviewed={digest(x['original']):x for x in revision['changes'] if x['previous_audit_id']}
        for rec in read(ROOT/'audit/scope_review.json'):
            if rec['decision']=='hold':
                key=digest(rec['original'])
                self.assertIn(key,reviewed)
                if key not in held:
                    self.assertIn(reviewed[key]['action'],('reject','quarantine','document'))

    def test_assignment_corrections(self):
        from granular_mapper import _format_ref_string as fmt
        pairs=read(ROOT/'maps/income_tax_2025.json')['pairs']
        edges={(fmt(p['new']),fmt(p['old'])):p for p in pairs}
        self.assertNotIn(('175(8)','94(8)'),edges)
        self.assertIn(('175(9)(a)','94(8)(a)'),edges)
        self.assertIn(('175(8)','94(7)'),edges)
        self.assertIn(('61(2) (Table: Sl. No. 1)','44B(2)(ii)'),edges)
        self.assertNotIn(('61(2) (Table: Sl. No. 3)','44B(2)(ii)'),edges)
        self.assertIn(('6(8)','6(1A) (Explanation)'),edges)
        for sub in ('ii','iii','iv','v'):
            self.assertIn(('273(5)',f'144B(3)({sub})'),edges)
        for new,old,rule in [('273(1)','144B(6)(v)','176(3)(e)'),
                             ('379(1)','245MA(a)(ii) (Explanation; Proviso)','199(b)(A)(II)')]:
            self.assertEqual(edges[new,old]['relation'],'partly')
            self.assertIn(rule,edges[new,old]['note'])

    def test_evidence_is_bound_to_each_claim(self):
        from statutory_review import verify_revision
        from section_review import inventory
        revision=read(ROOT/'decisions/statutory_review.json')
        nodes=inventory(ROOT)
        revision['documented'][0]['evidence'][0]['hash']='stale'
        with self.assertRaises(ValueError):
            verify_revision(ROOT, revision, nodes)

    def test_reconciliation_has_no_lost_rows(self):
        import csv
        with (ROOT/'audit/reconciliation_1908.csv').open(encoding='utf-8-sig') as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),1908)
        self.assertEqual(len({r['Previous ID'] for r in rows}),1908)
        self.assertEqual(sum(r['Decision'] in ('open','quarantine') for r in rows),
                         len(read(ROOT/'maps/income_tax_2025.json')['unconfirmed']))
