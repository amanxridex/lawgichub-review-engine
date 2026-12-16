"""Search within CBDT-linked sections and verify both statutory witnesses per decision."""
from pathlib import Path
from collections import defaultdict, Counter
from difflib import SequenceMatcher
import gzip, json, re
from common import canon_base_key, parse_cbdt_ref
from release_map import read, write, require, digest
from review_candidates import words

ROOT = Path(__file__).resolve().parents[1]

def inventory(root):
    return {i['id']:i for y in (1961,2025)
            for i in read(root/f'audit/inventory_{y}.json')['items']
            if i['provision_type']!='chapter'}

def verify(root):
    nodes=inventory(root)
    audit=root/'audit'
    scope=read(audit/'scope_review.json')
    resolutions=read(audit/'review_resolutions.json')
    pairs={digest(p) for p in read(root/'maps/income_tax_2025.json')['pairs']}
    require(len(scope)==len({r['audit_id'] for r in scope})==444,'Incomplete earlier audit')
    require(len({digest(r['original']) for r in scope})==444,'Repeated scope review')
    revision=read(root/'decisions/statutory_review.json')
    from statutory_review import verify_revision
    verify_revision(root,revision,nodes)
    superseded={digest(c['original']) for c in revision['changes']}
    for r in scope+resolutions:
        if 'original' in r:
            require(r['decision'] in ('hold','limit_to_part'),'Bad decision')
            limited=r['decision']=='limit_to_part'
            p=r['result'] if limited else r['original']
            if limited:
                require(r['original']['relation']=='same' and p['relation']=='partly'
                        and all(p[k]==r['original'][k] for k in ('new','old'))
                        and r['section_support'] and p['note'],'Unsupported scope edit')
        else:
            p=r['pair']
        require(digest(p) in pairs or (r.get('decision')=='hold' and digest(p) in superseded),'Decision missing from map')
        if r.get('decision')!='hold':
            require(len(r['evidence'])==2 and all(r['evidence']),'Missing witness')
        for e in r['evidence']:
            if not e:continue
            i=nodes[e['id']]
            require(i['text_hash']==e['hash'] and i['source_text'].startswith(e['excerpt']),
                    'Stale statutory text '+e['id'])
    return nodes

def search(root):
    inv=verify(root)
    linked=defaultdict(set)
    def section(i):return canon_base_key(i['section'])
    with gzip.open(root/'sources/cbdt_incometaxactcompares.json.gz') as f:
        for r in json.load(f)['items']:
            n=parse_cbdt_ref(r.get('childSectionTitle') or '',2025)
            o=parse_cbdt_ref(r.get('parentSectionTitle') or '',1961)
            if n and o:
                linked[2025,section(n)].add(section(o))
                linked[1961,section(o)].add(section(n))
    by=defaultdict(list)
    token={}; grams={}
    for k,i in inv.items():
        by[int(k[3:7]),section(i)].append(k)
        token[k]=words(i['source_text'])[:450]
        grams[k]=set(zip(token[k],token[k][1:]))
    for entry in read(root/'audit/candidate_review.json')['pending']:
        k=entry['source']
        y=int(k[3:7])
        secs=linked[y,section(inv[k])]
        pool={c for s in secs for c in by[1961+2025-y,s]}
        if entry['id_1961'] and entry['id_2025']:pool.add(entry['id_1961'])
        pool.discard(k)
        def overlap(j):
            a,b=grams[k],grams[j]
            return len(a&b)/max(1,min(len(a),len(b))**.65*max(len(a),len(b))**.35)
        def score(j):
            a,b=token[k],token[j]
            z=SequenceMatcher(None,a,b,autojunk=False)
            i,_,h=z.find_longest_match()
            return round(z.ratio(),4),h,' '.join(a[i:i+h])[:140]
        candidates=sorted(pool,key=lambda j:(-overlap(j),j))[:8]
        res=sorted([(score(j),j) for j in candidates],reverse=True)[:3]
        if not res:reason='no_section_candidate'
        elif len(token[k])<6:reason='inspect_parent_context'
        elif entry['id_2025'] and entry['id_1961'] and entry['id_1961']!=res[0][1]:reason='different_leading_candidate'
        elif res[0][0][1]<5:reason='weak_shared_wording'
        elif len(res)>1 and res[0][0][0]-res[1][0][0]<.05:reason='competing_candidates'
        else:reason='check_scope_and_exceptions'
        yield dict(id=entry['id'],source=k,search_count=len(pool),sections=sorted(secs),
                   reason=reason,candidates=[dict(id=j,sequence=s,shared_length=h,phrase=t,
                   excerpt=inv[j]['source_text'][:320],hash=inv[j]['text_hash']) for (s,h,t),j in res])

if __name__=='__main__':
    rows=list(search(ROOT))
    write(ROOT/'audit/section_candidates.json',rows)
    print(Counter(r['reason'] for r in rows))
