"""Public, checksum-verified fallback for slow monolithic HF downloads.
No account tokens, no changes to global Hugging Face settings.
"""
import concurrent.futures
import hashlib
import json
import os
import time
import urllib.request
from pathlib import Path

from rag.settings import Settings

REVISION='46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59'
REPO='Qdrant/bge-small-zh-v1.5'
SHA='1294ea4b6331115a353d81f96b85e8c8d7fdcc284453d5b2fab5b016230aad38'
SIZE=94781076
PART_SIZE=256*1024


def main():
    cache=Path(Settings.from_env().cache_dir)/'models--Qdrant--bge-small-zh-v1.5'
    cached=cache/'blobs'/SHA
    if cached.exists() and cached.stat().st_size==SIZE and hashlib.sha256(cached.read_bytes()).hexdigest()==SHA:
        print('Verified cached model weights already present; no download required',flush=True)
        return
    parts=cache/'download-parts-256k'
    parts.mkdir(parents=True,exist_ok=True)
    started=time.monotonic()
    def download(start):
        end=min(start+PART_SIZE,SIZE)-1
        path=parts/str(start)
        if path.exists() and path.stat().st_size==end-start+1:return
        for attempt in range(3):
            try:
                url=f'https://huggingface.co/{REPO}/resolve/{REVISION}/model_optimized.onnx'
                request=urllib.request.Request(url,headers={'Range':f'bytes={start}-{end}'})
                began=time.monotonic()
                with urllib.request.urlopen(request,timeout=20) as response:
                    if response.status!=206 or not response.headers.get('Content-Range','').startswith(f'bytes {start}-{end}/'):
                        raise ValueError('Server did not honor byte range')
                    data=bytearray()
                    while len(data)<end-start+1:
                        block=response.read(min(65536,end-start+1-len(data)))
                        if not block:break
                        data.extend(block)
                        if time.monotonic()-began>45:raise TimeoutError('Part download deadline')
                if len(data)!=end-start+1:raise ValueError('Incomplete part')
                path.write_bytes(data)
                print(f'part {start//PART_SIZE+1}/{(SIZE+PART_SIZE-1)//PART_SIZE} verified length',flush=True)
                return
            except Exception as exc:
                if attempt==2:raise RuntimeError('Public weight download failed: '+type(exc).__name__) from None
    starts=list(range(0,SIZE,PART_SIZE))
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(download,starts))
    blob=cache/'blobs'/SHA
    blob.parent.mkdir(parents=True,exist_ok=True)
    temporary=blob.with_suffix('.assembled')
    digest=hashlib.sha256()
    with temporary.open('wb') as output:
        for start in starts:
            data=(parts/str(start)).read_bytes();output.write(data);digest.update(data)
    if temporary.stat().st_size!=SIZE or digest.hexdigest()!=SHA:
        temporary.unlink()
        raise RuntimeError('Weight SHA256 mismatch')
    os.replace(temporary,blob)
    snapshot=cache/'snapshots'/REVISION
    snapshot.mkdir(parents=True,exist_ok=True)
    target=snapshot/'model_optimized.onnx'
    if not target.exists():target.symlink_to(Path('../../blobs')/SHA)
    result={'repo':REPO,'revision':REVISION,'sha256':SHA,'bytes':SIZE,'elapsed_seconds':time.monotonic()-started,
            'method':'public HTTP byte ranges, 8 workers; full SHA256 verified'}
    Path('artifacts/day5/model-download.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result),flush=True)


if __name__=='__main__':main()
