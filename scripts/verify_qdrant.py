"""Read-only checks by default; --restart restarts only this Compose Qdrant service."""
import argparse
import hashlib
import json
import sys
import shutil
import subprocess
import time
from pathlib import Path

import httpx
from rag.settings import Settings


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--restart',action='store_true')
    parser.add_argument('--reopen',action='store_true')
    parser.add_argument('--snapshot-local',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    settings=Settings.from_env()
    if settings.mode == 'local':
        if args.restart:
            raise SystemExit('Local mode has no Docker service; use --reopen, not --restart')
        from qdrant_client import QdrantClient
        client=QdrantClient(path=settings.local_path)
        try:
            points=[];offset=None
            while True:
                batch,offset=client.scroll(settings.collection,limit=100,offset=offset,with_payload=True,with_vectors=False)
                points.extend(batch)
                if offset is None:break
            before={str(point.id):hashlib.sha256(json.dumps(point.payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest() for point in points}
        finally:client.close()
        if args.snapshot_local:
            print(json.dumps(before,sort_keys=True));return
        after=json.loads(subprocess.check_output([sys.executable,'-m','scripts.verify_qdrant','--snapshot-local'],text=True))
        result={'deployment':'Qdrant client local persistent mode (explicit Docker fallback)',
                'local_path':settings.local_path,'before':before,'after':after,
                'persistence_verified':before==after and bool(after),
                'verification':'Closed client and reopened database in a new Python process; compared all Point IDs and payload hashes',
                'REST_verified':False,'health_endpoint_verified':False,'dashboard_verified':False,
                'docker_restart_verified':False}
        if not result['persistence_verified']:raise RuntimeError('Local persistence check failed')
        Path('artifacts/day5/qdrant-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        print(json.dumps({'mode':'local','points':len(before),'persistence_verified':True}));return
    def read():
        with httpx.Client(base_url=settings.url,timeout=10,trust_env=False) as client:
            result={}
            for path in ['/','/healthz','/readyz','/dashboard/','/collections',f'/collections/{settings.collection}']:
                response=client.get(path)
                result[path]={'status':response.status_code}
                if path not in ['/dashboard/','/healthz','/readyz'] and response.status_code==200:
                    result[path]['body']=response.json()
                response.raise_for_status()
            points=client.post(f'/collections/{settings.collection}/points/scroll',json={'limit':200,'with_payload':False,'with_vector':False})
            points.raise_for_status()
            result['point_ids']=sorted(str(p['id']) for p in points.json()['result']['points'])
            return result
    before=read();result={'deployment':'Docker standalone Qdrant','url':settings.url,'before':before}
    if args.restart:
        compose=Path('compose.yaml').resolve()
        # Prefer native daemon when WSL integration is available, otherwise existing Windows CLI.
        native=shutil.which('docker')
        native_ok=native and subprocess.run([native,'version'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
        if native_ok:command=[native,'compose','-f',str(compose)]
        else:
            path=subprocess.check_output(['wslpath','-w',str(compose)],text=True).strip()
            command=['docker.exe','compose','-f',path]
        subprocess.run(command+['restart','qdrant'],check=True)
        after=None
        for _ in range(30):
            try:after=read();break
            except (httpx.HTTPError,ValueError):time.sleep(1)
        if after is None:raise RuntimeError('Qdrant did not recover')
        result['after']=after
        result['persistence_verified']=before['point_ids']==after['point_ids'] and bool(after['point_ids'])
        if not result['persistence_verified']:raise RuntimeError('Point persistence verification failed')
    Path('artifacts/day5/qdrant-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'REST_and_dashboard':'ok','points':len(before['point_ids']),'persistence_verified':result.get('persistence_verified')},ensure_ascii=False))


if __name__=='__main__':main()
