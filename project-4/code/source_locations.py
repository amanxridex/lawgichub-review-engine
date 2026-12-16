"""Verify statutory text locations for every released pair. This does not test legal equivalence."""
import collections
import gzip
import json
import re
from pathlib import Path
from release_map import read,write,require,digest
from section_review import inventory
from statutory_review import normalized
from granular_mapper import _format_ref_string as fmt
from common import canon_base_key

def components(label):
    if label=='393(1) (Table: Sl. No. 2(i) & 2(ii))':
        return ['393(1)(i) (Table: Sl. No. 2)','393(1)(ii) (Table: Sl. No. 2)']
    if label.startswith('10(15)'):
        parts={
            '10(15)(iii), (iv)(c) to (iv)(f), (iv)(g) & (iv)(h)':
                ['(iii)','(iv)(c)','(iv)(d)','(iv)(e)','(iv)(f)','(iv)(g)','(iv)(h)'],
            '10(15)(iic) & (iv)(i)':['(iic)','(iv)(i)'],
            '10(15)(iiia) to (iv)(b), (iv)(fa)':
                ['(iiia)','(iiib)','(iiic)','(iv)(a)','(iv)(b)','(iv)(fa)']}
        if label in parts:return ['10(15)'+s for s in parts[label]]
    group=re.fullmatch(r'(\d+)\((\d+)\) (to|&) \((\d+)\)',label)
    if group:
        sec,first,sep,last=group.groups()
        a,b=int(first),int(last)
        return [f'{sec}({n})' for n in (range(a,b+1) if sep=='to' else (a,b))]
    table=re.fullmatch(r'(393\(\d\)) \(Table: Sl. No. (.+)\)',label)
    if table and ('&' in table[2] or ',' in table[2]):
        return [f'{table[1]} (Table: Sl. No. {n.strip()})' for n in re.split(r'[,&]',table[2])]
    return [label]

def audit(root):
    items=inventory(root)
    by_ref={(int(i['id'][3:7]),fmt(i)):i for i in items.values() if i['provision_type']!='table'}
    m=read(root/'maps/income_tax_2025.json')
    with gzip.open(root/'sources/income_tax_acts_snapshot.json.gz') as f:
        data=json.load(f)
    sections={(year,key):normalized(i['text']) for year in (1961,2025)
              for key,i in data['sec_'+str(year)].items()}
    cleaned={(year,key):normalized(i['clean_body']) for year in (1961,2025)
             for key,i in data['sec_'+str(year)].items()}
    # The printed locators and the parser hierarchy differ. Preserve both.
    aliases={'393(1) (Table: Sl. No. 5(ii))':'393(1)(ii) (Table: Sl. No. 5; Col. Thresh)',
             '393(1) (Table: Sl. No. 5(iii))':'393(1)(b)(iii) (Table: Sl. No. 5; Col. Thresh)',
             '10(15)(iv)(i)':'10(15)(h)(i)'}
    for letter in ('d','e','f','fa','g','h'):
        aliases[f'10(15)(iv)({letter})']=f'10(15)({letter})'
    exceptions=[]
    counts=collections.Counter()
    for j,p in enumerate(m['pairs']):
        for side,year in [('new',2025),('old',1961)]:
            ref=p[side]
            section=canon_base_key(ref['section'])
            body=sections.get((year,section))
            require(body,'Missing section '+section)
            label=fmt(ref)
            if not ref.get('sub') and not ref.get('part') and label in ('194-I','115V-I'):
                label=label.replace('-','')
            for sub in components(label) if (year,label) not in by_ref else [label]:
                n=by_ref.get((year,aliases.get(sub,sub)))
                witness=normalized(n['source_text']) if n else ''
                reason=('compound or missing node' if not n else 'short fragment' if len(witness)<12 else
                        'located' if witness in body else
                        'cleaned text only' if witness in cleaned[year,section] else 'inspect source transformation')
                if sub in aliases and reason in ('located','cleaned text only'):
                    reason='parser hierarchy differs'
                if sub=='Schedule IV' and reason=='inspect source transformation':
                    from sources_io import _merge_2025_ordinance_schedule_iv
                    merged=data['sec_2025']['SCH_4'].copy()
                    _merge_2025_ordinance_schedule_iv(merged,str(root/'sources'))
                    cut=witness.rfind('amendedwef')
                    if merged.get('has_ordinance_2_2026') and cut>0 and witness[:cut]==cleaned[year,section] and normalized(merged['text']).endswith(witness[cut:]):
                        reason='verified combined ordinance'
                counts[reason]+=1
                if reason!='located':
                    exceptions.append(dict(pair_index=j,side=side,reference=sub,reason=reason,
                                           node=n['id'] if n else None))
    report=dict(map_sha256=digest(m),pairs=len(m['pairs']),reference_components=dict(counts),
                exceptions=exceptions)
    write(root/'audit/source_locations.json',report)
    print(counts)

if __name__=='__main__':
    audit(Path(__file__).resolve().parents[1])
