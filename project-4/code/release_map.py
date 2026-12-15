"""Versioned, fail-closed replay of reviewed changes to a clean statutory build."""
from pathlib import Path
from collections import Counter
from hashlib import sha256
import json

TABLES = ('pairs','new_only','old_only','unconfirmed','conflicts')

def encoded(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()

def digest(obj):
    return sha256(encoded(obj)).hexdigest()

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def write(path,obj):
    path=Path(path)
    tmp=path.with_suffix('.partial')
    tmp.write_bytes((json.dumps(obj,indent=2,ensure_ascii=False)+'\n').encode())
    tmp.replace(path)

def require(condition,message):
    if not condition:raise ValueError(message)

def baseline_sig(data):
    # Ignore transient build metadata and generation order, but preserve multiplicity.
    return digest({k:sorted(map(digest,v)) if k in TABLES else v for k,v in data.items() if k!='metadata'})

def replay(clean,ledger):
    require(ledger['schema']==1,'Unsupported decision ledger')
    require(baseline_sig(clean)==ledger['base_sha256'],'Fresh mapping differs from pinned baseline. Review upstream changes before rebasing.')
    result=dict(clean)
    for name,change in ledger['tables'].items():
        require(name in TABLES,'Unknown mapping table')
        live={digest(row):row for row in clean[name]}
        require(len(live)==len(clean[name]),'Duplicate source record in '+name)
        for key in change['remove']:
            require(key in live,'Missing or repeated withdrawal in '+name)
            del live[key]
        for row in change['add']:
            key=digest(row)
            require(key not in live,'Duplicate addition in '+name)
            live[key]=row
        order=change['order']
        require(len(order)==len(live) and set(order)==live.keys(),'Incomplete row order in '+name)
        result[name]=[live[k] for k in order]
    result['metadata']=ledger['metadata']
    require(result['metadata']['counts']=={t:len(result[t]) for t in TABLES},'Incorrect metadata counts')
    require(digest(result)==ledger['release_sha256'],'Replayed mapping digest mismatch')
    return result

def compare(expected,actual):
    if encoded(expected)!=encoded(actual):
        differences=[k for k in sorted(set(expected)|set(actual)) if expected.get(k)!=actual.get(k) or (k in expected)!=(k in actual)]
        raise ValueError('Production mismatch in '+', '.join(differences))
    return digest(actual)
