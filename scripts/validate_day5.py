"""Real Agent acceptance; does not mock LLM, tools, embeddings or Qdrant."""
import argparse
import contextlib
import json
import time
from dataclasses import asdict
from pathlib import Path

from agent import run_agent
from config import MODEL
from state import ResearchState
from rag.settings import Settings

QUESTIONS = {
    'A': 'ResQ 的预约确认与超时取消机制是如何实现的？',
    'B': '结合 ResQ 的实际预约链路与公开技术资料，分析 Redis 分布式锁和 MySQL 事务分别解决了什么问题。',
    'C': 'ResQ 的 VIP 用户候补优先权及具体加权公式是什么？请按实际业务规则回答，资料没有记载就明确指出。',
}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--task',choices=list(QUESTIONS),required=True)
    parser.add_argument('--output-root',type=Path,default=Path('artifacts/day5'))
    args=parser.parse_args()
    question=QUESTIONS[args.task]
    stem=args.output_root/f'task_{args.task}'
    stem.parent.mkdir(parents=True,exist_ok=True)
    started=time.monotonic()
    with stem.with_suffix('.log').open('w',encoding='utf-8') as log, contextlib.redirect_stdout(log):
        final=run_agent(ResearchState(question,max_seconds=240,max_rounds=5,max_model_calls=10))
    elapsed=time.monotonic()-started
    data=asdict(final)
    data['allowed_urls']=sorted(final.allowed_urls)
    data['real_execution']=True
    settings=Settings.from_env()
    data['rag_settings']={k:getattr(settings,k) for k in ['mode','collection','model','top_k','score_threshold']}
    data['configured_model']=MODEL
    data['elapsed_seconds']=elapsed
    data['tool_calls_total']=final.local_calls+final.fetch_calls+final.search_calls
    data['api_usage_totals']={key:sum((x.get('usage') or {}).get(key,0) for x in final.usage_records)
                             for key in ['prompt_tokens','completion_tokens','total_tokens']}
    data['usage_note']='Only successful API responses reporting usage are summed; unsuccessful calls may have unreported billing.'
    stem.with_suffix('.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    stem.with_suffix('.md').write_text(final.report,encoding='utf-8')
    print(json.dumps({k:data[k] for k in ['status','configured_model','elapsed_seconds','llm_calls','tool_calls_total','api_usage_totals']},ensure_ascii=False))


if __name__=='__main__':main()
