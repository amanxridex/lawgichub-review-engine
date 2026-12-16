"""Rank independent cross-Act text matches. Candidates do not confer legal equivalence."""
import collections, json, re, math, pathlib
from difflib import SequenceMatcher
from release_map import read,write,require

def words(t):
    t=re.sub(r'^\s*(?:\([^()]+\)|\d+\.)\s*','',t.casefold())
    t=re.sub(r'(?<=\w)-\s+(?=[a-z])','',t)
    return re.findall(r'[a-z]+|\d+|[%<>]',t)

def rank(audit, records):
    def read(n):return json.loads((audit/(n+'.json')).read_text(encoding='utf8'))
    nodes={i['id']:i for yr in (1961,2025) for i in read('inventory_'+str(yr))['items'] if i['provision_type']!='chapter'}
    tokens={k:words(i['source_text']) for k,i in nodes.items()}
    grams={k:set(zip(v,v[1:])) for k,v in tokens.items()}
    ix=collections.defaultdict(list)
    for k,gs in grams.items():
        for g in gs:ix[g].append(k)
    ledger={r['investigation_id']:r for r in read('final_unconfirmed_resolution')['resolutions']}
    for u in records:
        uid=re.search(r'UC_\d+',u['why']).group()
        r=ledger[uid]
        src=r['new_node_id'] or r['old_node_id']
        if not src or src not in nodes:raise ValueError(uid)
        scores=collections.Counter()
        for g in sorted(grams[src]):
            if len(ix[g])>800:continue
            for k in ix[g]:
                if k[:7]!=src[:7]:scores[k]+=math.log(len(nodes)/len(ix[g]))
        candidates=set(k for k,_ in sorted(scores.items(),key=lambda x:(-x[1],x[0]))[:12])
        candidates.update(x['ref'] for x in r['candidates_examined'] if x.get('ref') in nodes)
        if r['new_node_id'] and r['old_node_id']:candidates.add(r['old_node_id'])
        ranked=[]
        for k in sorted(candidates):
            if k[:7]==src[:7]:continue
            a,b=tokens[src],tokens[k]
            sim=SequenceMatcher(None,a[:400],b[:400],autojunk=False).ratio() if a and b else 0
            ranked.append(dict(id=k,sequence=round(sim,4),reference=nodes[k]['source_reference'],text=nodes[k]['source_text'][:280],number_differences=sorted(set(re.findall(r'\d+', ' '.join(a)))^set(re.findall(r'\d+', ' '.join(b))))))
        ranked.sort(key=lambda x:-x['sequence'])
        yield dict(id=uid,original_new=u['new'],original_old=u['old'],id_1961=r['old_node_id'],id_2025=r['new_node_id'],source=src,text=nodes[src]['source_text'][:280],source_hash=nodes[src]['text_hash'],candidates=ranked[:3])

def reconcile(root):
    audit=root/'audit'
    m=read(root/'maps'/'income_tax_2025.json')
    history=read(audit/'final_unconfirmed_resolution.json')['resolutions']
    ids=[r['investigation_id'] for r in history]
    require(len(set(ids))==len(ids)==1891,'Invalid baseline ledger')
    original=[u for u in m['unconfirmed'] if u['why'].startswith('[UC_')]
    resolved=read(audit/'review_resolutions.json')
    reviews=read(audit/'review_32.json')+read(audit/'second_review.json')
    reopened=[r for r in reviews if r['decision']=='reopen']
    later=read(root/'decisions/statutory_review.json')['changes']
    quarantine=[r['hold'] for r in later if r['action']=='quarantine']
    require(quarantine==[u for u in m['unconfirmed'] if u['why'].startswith('[F')],'Quarantine mismatch')
    reopened.extend(quarantine)
    require(len(original)+len(reopened)==len(m['unconfirmed']),'Unexplained unconfirmed references')
    done={k:row['pair'] for row in resolved for k in row['ids']}
    for row in resolved:
        require(row['pair'] in m['pairs'],'Resolution missing from release')
    for rec in reviews:
        p=rec['original']
        linked=any(i['new']==p['new'] and i['old']==p['old'] for i in m['pairs'])
        require(linked==(rec['decision']!='reopen'),'Review decision mismatch')
    pending=list(rank(audit,original))
    for rec in pending:
        rec['outcome']='retain_for_review'
        rec['reason']='Candidate retrieval only. Check scope, exclusions, parent and incorporation before promotion.'
    active={r['id'] for r in pending}
    require(len(active)==len(pending) and not active.intersection(done),'Repeated or contradictory review ID')
    require(len(active|set(done))==1576,'Prior queue not completely reconciled')
    held={r['investigation_id'] for r in history if r['disposition']=='retained_unconfirmed'}
    require(active|set(done)<=held,'Unknown queue IDs')
    return dict(prior_queue_count=1576,confirmed_ids=sorted(done),pending_count=len(pending),
                prior_deduplicated=sorted(held-active-set(done)),reopened_count=len(reopened),
                final_unconfirmed=len(m['unconfirmed']),pending=pending)

if __name__=='__main__':
    root=pathlib.Path(__file__).resolve().parents[1]
    out=reconcile(root)
    write(root/'audit'/'candidate_review.json',out)
    print({k:v for k,v in out.items() if k!='pending'})
