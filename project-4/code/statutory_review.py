"""Reconcile the original 1,908 investigations to verified witnesses or visible holds."""
import collections
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
from granular_mapper import _format_ref_string as fmt
from common import canon_base_key, parse_cbdt_ref
from release_map import read, write, digest, require

ROOT = Path(__file__).resolve().parents[1]
PRIOR = '01bf79686d20987ebcbe9a25677f1f3caf50e8a0'

def verify_revision(root, revision, nodes):
    m=read(root/'maps/income_tax_2025.json')
    pairs={digest(p) for p in m['pairs']}
    pending={digest(u) for u in m['unconfirmed']}
    require(revision['previous_commit']==PRIOR,'Unexpected baseline commit')
    require(revision['previous_sha256']=='7a47cba9eb648d5b8544122a2333305fd1a812625f73bfa4a6e3bbca3d543e07','Unexpected baseline map')
    changes=revision['changes']
    flags=[r['previous_audit_id'] for r in changes if r['previous_audit_id']]
    require(len(set(flags))==len(flags)==329,'Missing prior warnings')
    require(len({digest(r['original']) for r in changes})==len(changes),'Duplicate decision')
    docs={digest(r['pair']):r for r in revision['documented']}
    require(len(docs)==len(revision['documented']),'Duplicate documentary mapping')
    previous={x['id']:x for x in revision['previous_open']}
    require(len(previous)==len(revision['previous_open'])==1579,'Wrong previous queue')
    done={}
    with gzip.open(root/'sources/cbdt_incometaxactcompares.json.gz') as source:
        anchors={}
        for row in json.load(source)['items']:
            n=parse_cbdt_ref(row.get('childSectionTitle') or '',2025)
            o=parse_cbdt_ref(row.get('parentSectionTitle') or '',1961)
            if n and o:anchors[str(row['id'])]=(canon_base_key(n['section']),canon_base_key(o['section']))
    for key,doc in docs.items():
        p=doc['pair']
        require(key in pairs and p['note'],'Missing reviewed pair or reason')
        require(len(doc['evidence'])==2,'Both texts required')
        for e,side,year in zip(doc['evidence'],('new','old'),('2025','1961')):
            i=nodes[e['id']]
            require(i['id'].startswith('ITA'+year+'/') and fmt(i)==fmt(p[side]),'Witness locator mismatch')
            require(i['text_hash']==e['hash'] and e['excerpt'] and i['source_text'].startswith(e['excerpt']),'Statutory witness changed')
        sections=tuple(canon_base_key(p[side]['section']) for side in ('new','old'))
        refs=re.findall(r'API \(id=(\d+)\)',' '.join(p['confirmed_against']))
        require(all(anchors.get(k)==sections for k in refs),'Wrong CBDT reference')
        if 'Enabling section only' in p['note']:
            require(p['relation']=='partly' and any(x.startswith('https://') for x in p['confirmed_against']),'Missing rule citation')
            require((sections==('273','144B') and 'rule 176(' in p['note']) or
                    (sections==('379','245MA') and 'rule 199(' in p['note']),'Wrong enabling provision')
        for uid in doc['ids']:
            require(uid in previous and uid not in done,'Unexpected or repeated review')
            old=previous[uid]
            require(any(old[s] and old[s]==fmt(p[s]) for s in ('new','old')),'Neither locator retained')
            done[uid]=p
    for uid,row in previous.items():
        require((row['sha256'] in pending)==(uid not in done),'Unexplained queue change '+uid)
    for r in changes:
        key=digest(r['original'])
        if r['action']=='document':
            require(digest(r['result']) in docs and all(r['result'][s]==r['original'][s] for s in ('new','old')),'Missing supporting record')
        else:
            require(key not in pairs,'Rejected claim still present')
            if r['action']=='quarantine':
                require(digest(r['hold']) in pending and all(fmt(r['original'][s])==r['hold'][s] for s in ('new','old')),'Lost hold')
            else:
                require(r['action']=='reject' and r['reason'],'Unexplained withdrawal')
    return done

def normalized(s):
    return re.sub(r'[^a-z0-9]+','',s.casefold())

def build(root):
    from section_review import inventory
    nodes=inventory(root)
    d=read(root/'decisions/statutory_review.json')
    done=verify_revision(root,d,nodes)
    snapshots=root/'sources/income_tax_acts_snapshot.json.gz'
    with gzip.open(snapshots) as f:
        data=json.load(f)
    bodies={(y,k):normalized(i['text']+' '+i['clean_body']) for y in (2025,1961)
            for k,i in data['sec_'+str(y)].items()}
    index={(int(i['id'][3:7]),fmt(i)):i for i in nodes.values() if i['provision_type']!='table'}
    candidates={x['id']:x for x in read(root/'audit/section_candidates.json')}
    global_hits={x['id']:x for x in read(root/'audit/candidate_review.json')['pending']}
    m=read(root/'maps/income_tax_2025.json')
    raw=read(root/'audit/all_flagged_pairs.json')['flagged_pairs']
    held={digest(m['pairs'][r['pair_index']]) for r in raw}
    result=[]
    def record(uid,new,old,action,note,pair=None):
        sides=[index.get((2025,new)),index.get((1961,old))]
        suggestion=None
        if uid in candidates:
            q=candidates[uid]
            primary=nodes[q['source']]
            j=0 if primary['id'].startswith('ITA2025/') else 1
            sides[j]=primary
            if q['candidates'] or global_hits[uid]['candidates']:
                suggestion=nodes[(q['candidates'] or global_hits[uid]['candidates'])[0]['id']]
                if not sides[1-j]:sides[1-j]=suggestion
        if pair:
            sides=[index.get((y,fmt(pair[s]))) for s,y in [('new',2025),('old',1961)]]
        def check(v,year,ref):
            composite=re.fullmatch(r'393([(][24][)]) [(]Table: Sl[.] No[.] (\d+)(?:, | & )(\d+)[)]',ref)
            if not v and composite and year==2025:
                part,a,b=composite.groups()
                rows=[index[year,f'393{part} (Table: Sl. No. {n})'] for n in (a,b)]
                parts=[check(i,year,'') for i in rows]
                return [' | '.join(e[0] for e in parts),' | '.join(e[1] for e in parts),
                        'located' if all(e[2]=='located' for e in parts) else 'inspect extraction',
                        ' | '.join(e[3] for e in parts)]
            if not v:return ['','','unresolved locator','']
            t=normalized(v['source_text'])
            body=bodies.get((int(v['id'][3:7]),v['canon_section']),'')
            status='short fragment' if len(t)<12 else 'located' if t in body else 'inspect extraction'
            excerpt=v['source_text'][:400]
            if len(t)<12:
                parent=nodes.get(v['parent_id'])
                if parent:excerpt+=' [Parent '+parent['id']+'] '+parent['source_text'][:240]
            return [v['id'],v['text_hash'],status,excerpt]
        left,right=check(sides[0],2025,new),check(sides[1],1961,old)
        markers=[]
        if all(sides):
            for tag,pattern in [('amount or percentage',r'\d+(?:[.,]\d+)*\s*%|(?:rupees|INR|[`₹])\s*[\d,]+'),
                                ('date or duration',r'\b\d+\s+(?:days?|years?|months?)\b'),
                                ('exception or negation',r'\b(?:not|except|unless|excluding|without)\b')]:
                a,b=[set(re.findall(pattern,i['source_text'].lower())) for i in sides]
                if a!=b:markers.append(tag)
        status='held by audit' if pair and digest(pair) in held else ('screened' if pair else '')
        result.append([uid,new,old,action,status,note,suggestion['id'] if suggestion else '',', '.join(markers),*left,*right])
    for row in d['previous_open']:
        uid=row['id']
        p=done.get(uid)
        reason=p['note'] if p else candidates.get(uid,{}).get('reason','previous rejection remains open')
        record(uid,row['new'],row['old'],'document' if p else 'open',reason,p)
    for r in d['changes']:
        if not r['previous_audit_id']:continue
        p=r['original']
        record('audit-'+str(r['previous_audit_id']),fmt(p['new']),fmt(p['old']),r['action'],
               r.get('reason') or r['hold']['why'],r.get('result'))
    require(len(result)==len({r[0] for r in result})==1908,'Prior review coverage failure')
    with (root/'audit/reconciliation_1908.csv').open('w',encoding='utf-8-sig',newline='') as out:
        w=csv.writer(out)
        w.writerow(['Previous ID','Original 2025','Original 1961','Decision','Current screen','Scope or review reason','Candidate only','Text signals']+
                   [str(y)+' '+field for y in [2025,1961] for field in ['node','hash','source check','excerpt']])
        for row in result:
            w.writerow(["'"+v if v.lstrip().startswith(('=','+','-','@')) else v for v in row])
    summary=dict(previous_commit=PRIOR,snapshot_sha256=hashlib.sha256(snapshots.read_bytes()).hexdigest(),
                 decisions=dict(collections.Counter(x[3] for x in result)),
                 source_checks=dict(collections.Counter(x[j] for x in result for j in (10,14))),
                 raw_warnings=len(held),unconfirmed=len(m['unconfirmed']),legal_signoff=False)
    write(root/'audit/reconciliation_summary.json',summary)
    print(summary)

if __name__=='__main__':
    build(ROOT)
