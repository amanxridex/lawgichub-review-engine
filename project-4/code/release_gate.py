"""Generate an explicit review queue and an automated-screen allowlist for this release."""
from pathlib import Path
from collections import Counter
import csv, json, re
from release_map import read, require, write, digest
from granular_mapper import _format_ref_string as fmt

PASS={'PASS','PASS_STRUCTURAL_OR_INCORPORATED','PASS_CONTAINER_CONSENSUS'}

def screen(m,report):
    audited=report['audited_pairs']
    require(sorted(r['pair_index'] for r in audited)==list(range(len(m['pairs']))),'Incomplete audit coverage')
    require(len(set(r['audit_id'] for r in audited))==len(audited),'Repeated audit ID')
    require(dict(Counter(i['verdict'] for i in audited))==report['verdict_counts'],'Verdict count drift')
    passed=[]
    held=[]
    for r in audited:
        pair=m['pairs'][r['pair_index']]
        require(all(pair[k]==r[k] for k in ('new','old','relation')),'Stale audit reference')
        if r['verdict'] in PASS:
            passed.append(r['pair_index'])
        else:
            held.append(r)
    require(len(held)==len(report['anomalies']) and
            sorted(i['audit_id'] for i in held)==sorted(i['audit_id'] for i in report['anomalies']),
            'Flagged pair mismatch')
    return sorted(passed),held

def checked_pairs(root):
    """For engineering comparisons. Passing automation is not legal confirmation."""
    m=read(root/'maps/income_tax_2025.json')
    gate=read(root/'audit/release_gate.json')
    require(gate['map_sha256']==digest(m),'Stale review gate')
    passed,_=screen(m,read(root/'audit/accuracy_audit.json'))
    require(gate['automated_pass_indices']==passed,'Gate was modified')
    return [m['pairs'][i] for i in passed]

def build(root):
    folder=root/'audit'
    m=read(root/'maps/income_tax_2025.json')
    require(digest(m)==read(root/'decisions/release_delta.json')['release_sha256'],'Map differs from release')
    passed,held=screen(m,read(folder/'accuracy_audit.json'))
    cand={r['id']:r for r in read(folder/'candidate_review.json')['pending']}
    from section_review import verify
    verify(root)
    linked={r['id']:r for r in read(folder/'section_candidates.json')}
    require(set(cand)==set(linked),'Section search incomplete')
    history={(fmt(r['original']['new']),fmt(r['original']['old'])):r
             for f in ('review_32','second_review') for r in read(folder/(f+'.json'))
             if r['decision']=='reopen'}
    revision=read(root/'decisions/statutory_review.json')
    prior={r['sha256']:r['id'] for r in revision['previous_open']}
    for entry in revision['changes']:
        if entry['action']=='quarantine':
            u=entry['hold']
            history[u['new'],u['old']]=entry
            prior[digest(u)]='previous-audit-'+str(entry['previous_audit_id'])
    rows=[]
    for r in held:
        rows.append([r['verdict'],'audit-'+str(r['audit_id']),fmt(r['new']),fmt(r['old']),
                     r['relation'],' | '.join(r['flags']),r['new_excerpt'],r['old_excerpt'],'','','',''])
    for i,u in enumerate(m['unconfirmed']):
        match=re.search(r'UC_\d+',u['why'])
        uid=match.group() if match else prior[digest(u)]
        c=cand.pop(uid) if match else {}
        h=history.get((u['new'],u['old']),{})
        q=linked.get(uid,{})
        best=q.get('candidates',[None]) or [None]
        best=best[0] or {}
        require(c or h,'Missing evidence for reopened link')
        rows.append(['UNCONFIRMED',uid,u['new'],u['old'],'',u['why'],
            c.get('text','') if c.get('id_2025') else h.get('new_excerpt',''),c.get('text','') if c and not c.get('id_2025') else h.get('old_excerpt',''),
            ' | '.join(t['id'] for t in c.get('candidates',[])),q.get('reason','quarantined' if uid.startswith('previous-audit-') else 'reopened'),
            best.get('id',''),best.get('excerpt','')])
    require(not cand,'Unmatched pending records')
    gate=dict(map_sha256=digest(m),pair_count=len(m['pairs']),automated_pass_count=len(passed),
              held_pairs=len(held),unconfirmed=len(m['unconfirmed']),legal_signoff=False,
              manual_review_rows=len(rows),automated_pass_indices=passed)
    with (folder/'manual_review.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['Status','Review ID','2025 reference','1961 reference','Proposed relation','Issue','2025 excerpt','1961 excerpt','Candidates only','Review reason','Section candidate only','Candidate excerpt'])
        for row in rows:
            w.writerow(["'"+v if v and v.lstrip().startswith(('=','+','-','@')) else v for v in row])
    write(folder/'release_gate.json',gate)
    print({k:v for k,v in gate.items() if k!='automated_pass_indices'})

if __name__=='__main__':
    build(Path(__file__).resolve().parents[1])
