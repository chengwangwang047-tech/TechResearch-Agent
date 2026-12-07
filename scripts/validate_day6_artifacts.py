"""Recompute saved scores and validate actual artifacts without any generative API call."""
import argparse
import ast
import hashlib
import json
import re
import time
from pathlib import Path

from evaluation.dataset import load_cases, load_manifest, verify_collection
from evaluation.judge import answer_body, citation_validity, validate_judgment
from evaluation.metrics import aggregate_retrieval, retrieval_metrics
from evaluation.storage import ROOT, digest, read_json, write_json


def validate(*, qdrant=False, output=None):
    manifest, cases = load_manifest(), load_cases()
    local = [c for c in cases if c['category']=='local']
    by_case = {c['case_id']:c for c in cases}
    runs = ROOT/'artifacts/day6/runs'
    retrieval_count = 0
    for batch in ['retrieval_before','retrieval_rrf','sensitivity']:
        metadata = read_json(runs/batch/'run.json')['config']
        assert digest(local)==metadata['cases_hash'], 'Changed retrieval labels'
        records=[]
        for method in metadata['methods']:
            for k in metadata['ks']:
                group=[]
                for case in local:
                    row=read_json(runs/batch/f'{method}_k{k}_{case["case_id"]}.json')
                    assert row['status']=='ok', 'Do not silently skip failed retrieval'
                    expected=retrieval_metrics([h['chunk_id'] for h in row['results']],
                        [e['chunk_id'] for e in case['expected_evidence']],k)
                    assert row['metrics']==expected, 'Saved metric disagrees with raw ranking'
                    group.append(row)
                    retrieval_count+=1
                saved=read_json(runs/batch/'summary.json')[f'{method}@{k}']
                current=aggregate_retrieval(group)
                assert saved['macro']==current['macro']
                assert saved['hit_fraction']==current['hit_fraction']
                assert (saved['evaluated'],saved['failed'])==(12,0)
                records.extend(group)
    agent_count, model_attempts, configured_models = 0,0,set()
    for batch in ['agent_core','agent_sql_retest','agent_ablation']:
        directory=runs/batch
        events=[json.loads(line) for line in (directory/'events.jsonl').read_text().splitlines()]
        model_events=[e for e in events if e['kind']=='model']
        model_attempts+=len(model_events)
        configured_models.update(e.get('model','UNKNOWN') for e in model_events)
        for cid in read_json(directory/'run.json')['config']['case_ids']:
            row=read_json(directory/(cid+'.json'))
            assert row['real_execution'] is True
            attempts=[e for e in model_events if e['case_id']==cid]
            assert row['trace']['model_attempts']==len(attempts)
            assert row['state']['llm_calls']==len(attempts)
            assert not citation_validity(row['state']['report'],row['state']['evidence'])['invalid_unique']
            for evidence in row['state']['evidence']:
                if evidence['source_type']=='local':
                    original=next(c for c in manifest['chunks'] if c['chunk_id']==evidence['chunk_id'])
                    assert original['content']==evidence['content']
            assert (directory/(cid+'.md')).read_text()==row['state']['report']
            agent_count+=1
    judged, unknown, judgment_attempts = 0,0,0
    for batch in ['judge_core','judge_sql_retest','judge_ablation']:
        directory=runs/batch
        for cid in by_case:
            file=directory/(cid+'.json')
            if not file.exists():continue
            row=read_json(file)
            judgment_attempts+=len(row['attempts'])
            if row['status']=='ok':
                source=read_json(directory/(cid+'.input.json'))
                validate_judgment(row['judgment'],source['report'],source['actual_evidence'],source['expected_points'])
                judged+=1
            else:
                assert row['status']=='UNKNOWN' and row['quality'] is None
                unknown+=1
    model_attempts+=judgment_attempts
    delivery=read_json(ROOT/'artifacts/day6/delivery_summary.json')
    assert model_attempts==delivery['model_attempts']==37 and model_attempts<=48
    assert agent_count==5 and judged==4 and unknown==1
    inventory={}
    # Audit the frozen Day 6 suite; later service tests do not change its historical count.
    for file in [ROOT/name for name in ('test_agent.py','test_reliability.py','test_rag.py','test_evaluation.py')]:
        inventory[file.name]=sum(isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name.startswith('test_')
                                 for n in ast.walk(ast.parse(file.read_text())))
    assert sum(inventory.values())==delivery['tests']['after']==121
    document_hashes={}
    for category,name in [('reports','Day6_Evaluation_Report.md'),('learning','Day6_Evaluation_Learning_Guide.md'),('source','Day6_Source_Code_Overview.md')]:
        path=ROOT/'docs'/category/name
        text=path.read_text()
        assert len(re.findall(r'^```',text,re.M))%2==0, 'Unclosed Markdown fence'
        document_hashes[name]=hashlib.sha256(path.read_bytes()).hexdigest()
    guide=(ROOT/'docs/learning/Day6_Evaluation_Learning_Guide.md').read_text()
    for n in range(1,10): assert re.search(rf'^## 6\.{n}\b',guide,re.M)
    for n in range(1,12): assert re.search(rf'^### 6\.7\.{n}\b',guide,re.M)
    assert len(re.findall(r'^#### 专项选择题$',guide,re.M))==11
    assert len(re.findall(r'^### \d+\. ',guide.split('## 6.9',1)[1],re.M))==20
    validation={'status':'passed','documents':8,'chunks':50,'cases':20,'raw_retrieval_records_recomputed':retrieval_count,
        'real_agent_executions':agent_count,'real_unique_agent_cases':3,'real_model_attempts':model_attempts,
        'judge_reports_ok':judged,'judge_reports_unknown':unknown,'actual_response_models':sorted(configured_models),
        'test_inventory':inventory,'document_sha256':document_hashes,'human_verified':False}
    if qdrant:
        import httpx
        from rag.settings import Settings
        settings=Settings.from_env()
        validation['qdrant']=verify_collection(manifest,settings)
        response=httpx.get(settings.url,timeout=5,trust_env=False)
        response.raise_for_status()
        validation['qdrant_server']=response.json()
    output = Path(output) if output else ROOT/f'artifacts/maintenance/day6-validation-{time.time_ns()}.json'
    if output.exists():
        raise FileExistsError('Preserve existing validation output; choose a new path')
    write_json(output,validation)
    print(json.dumps(validation,ensure_ascii=False,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--qdrant',action='store_true',help='Also audit the existing live collection read-only')
    parser.add_argument('--output',type=Path,help='Write a new audit file without overwriting historical results')
    args=parser.parse_args()
    validate(qdrant=args.qdrant, output=args.output)
