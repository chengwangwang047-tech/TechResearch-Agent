import json
import time
from pathlib import Path
from rag.embedding import Embedder
from rag.settings import Settings


def main():
    started = time.monotonic()
    e = Embedder(Settings.from_env())
    samples = ['预约超时后释放被占用的时隙', 'MySQL 事务保证预约记录与时隙更新一起提交', '今天午餐吃番茄鸡蛋']
    vectors = e.documents(samples)
    query = e.query('待确认预约到期后如何取消并释放资源？')
    import numpy as np
    result = {'profile': e.profile, 'vector_name': e.vector_name,
              'dimension_measured': len(query), 'norm_measured': float(np.linalg.norm(query)),
              'tokenizer_truncation': e.model.model.tokenizer.truncation,
              'samples': [{'text': text, 'cosine': float(np.dot(query, vector))} for text, vector in zip(samples, vectors)],
              'elapsed_seconds': time.monotonic() - started}
    Path('artifacts/day5/embedding-probe.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__': main()
