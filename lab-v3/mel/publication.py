"""Publication may extend the remote canonical ledger, never replace its prefix."""
import argparse,json,sqlite3
from pathlib import Path
from .core import ROOT

def verify_prefix(database,local_manifest,remote_manifest):
    with sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True) as db:
        current=db.execute('SELECT seq,chain_hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
        if not current:raise ValueError('empty publication ledger')
        if (local_manifest.get('event_count'),local_manifest.get('head'))!=tuple(current):raise ValueError('local archive does not match ledger head')
        count=remote_manifest.get('event_count')
        if not isinstance(count,int) or count<0 or count>current[0]:raise ValueError('remote ledger newer or invalid; publication stopped')
        row=db.execute('SELECT chain_hash FROM events WHERE seq=?',(count,)).fetchone() if count else ['0'*64]
        if not row or row[0]!=remote_manifest.get('head'):raise ValueError('remote canonical prefix differs; publication stopped')
    return {'remote_events':count,'local_events':current[0],'canonical_prefix_verified':True}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('remote_manifest');a=parser.parse_args()
    local=json.loads((ROOT/'data/ledger-parts/manifest.json').read_text('utf8'))
    remote=json.loads(Path(a.remote_manifest).read_text('utf8'))
    print(json.dumps(verify_prefix(ROOT/'data/lab.sqlite',local,remote)))

if __name__=='__main__':main()
