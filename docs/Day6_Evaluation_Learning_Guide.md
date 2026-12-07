# Day 6 评测模块源码学习指南

本文面向已经写过 Java 后端、正在学习 Python Agent 的同学。理论只快速建立索引，重点是亲自追踪固定数据、运行器、State、API usage 和评审结果。代码片段直接从本次实际文件提取；本文中的实验数字来自保存的JSON。测试夹具另有标注，不把Mock当真实指标。

建议阅读路线：6.7.1看整体数据流 → 6.7.2认识标签 → 6.7.4手算一题 → 6.7.3读BM25 → 6.7.5执行检索 → 6.7.6追踪真实Agent → 6.7.7核对Judge → 其余工程部分 → 6.8失败分析 → 6.9面试口述。先把“数据从哪里来、如何变成指标、分母是什么”讲清，再背术语。

## 6.1 Benchmark、Baseline、Ground Truth 快速回顾

Benchmark 是固定的任务与评估规则，落在 evaluation/cases/resq_eval_v1.jsonl 和 metrics.py；不是一组好看的报告截图。Baseline 是可解释的对照，BM25Retriever不依赖生成模型，给向量检索一个实测参照。Ground Truth 是参考证据与答案要点，不是直接让同一个模型生成一段答案就视为正确。

本轮20题在首次检索前冻结；本地12、混合4、信息不足4。本地术语/口语各6。build_day6_cases.py把明确列出的原Day5 Chunk索引转成稳定ID，同时核对来源哈希。标注由Codex辅助核对，所有human_verified=false，仍应人工复核。`load_cases()`读取旁边的meta摘要，发现标签变化就拒绝混用。不要为了让结果更好而把local_010删掉或补进其错误召回的片段。

## 6.2 TF-IDF、BM25 与向量检索快速回顾

TF-IDF强调文档内出现频率和跨文档稀有程度。BM25Okapi增加词频饱和与长度归一化。本项目k1=1.5、b=0.75，分词由自己的tokenize统一，库只负责评分；它不会替你理解中文或替你清洗文本。

向量方案复用Day5的BAAI/bge-small-zh-v1.5、512维归一化向量和Qdrant Cosine，比较语义方向；BM25比较词法信号。E1两方同一50个Chunk、同一原始Query、同一Top-3。实测两者都11/12命中，不能预设向量必胜；BM25的整体Recall更高，而向量的MRR更高。分数的量纲不同，不能比较BM25得分6和Cosine 0.65谁“更可信”。

## 6.3 Hit、Recall、Precision、MRR、NDCG 快速回顾

指标函数为 metrics.retrieval_metrics。Hit只问有没有，Recall问参考集合收齐多少，Precision问固定K个位置的相关比例，MRR关注第一个相关位置，NDCG关注全部相关位置的折扣累计。

本轮BM25 Hit=11/12、Precision=20/36，向量Hit=11/12、Precision=19/36；同样的Hit可以有不同的覆盖和排序。主Recall为逐题宏平均h/R；不能把20/跨题参考总数当它。参考中含同一事实的多个可替代Chunk，因此严格Chunk Recall与答案要点覆盖也不同。算法细节与真实手算见6.7.4。

## 6.4 生成质量与引用快速回顾

Correctness依据参考事实，Faithfulness依据Agent实际取得的证据，Relevance依据问题方向，Completeness依据参考要点。Citation Validity先检查[S编号]能否对应来源；Citation Coverage看需引用的已审断言有没有引用；Citation Support看引用原文能否支持断言。它们不能互相替代。

本轮核心报告所有引用ID有效，local_007却把抢占资源的WHERE条件写成RESERVED，原文是AVAILABLE。这是编号合法、事实不正确且不忠于证据的实际例子。Judge抽到其他三条关键句，都判SUPPORTED，仍漏过此错误。评审分母必须写“抽样3条”，不能写“全文准确率100%”。

## 6.5 LLM-as-a-Judge、Latency、Token、Cost 快速回顾

judge.py是独立下游，不参与研究和写报告。它收到问题、实际报告/证据、固定参考点和评分规则；忠实度只许看actual_evidence，正确性和完整性才可看reference_evidence。结构、引用ID和摘录都要校验；失败是UNKNOWN，不是Agent答错。

EvaluationTrace记录真实函数的perf_counter耗时，usage_summary汇总API返回字段。尝试数包括失败；有usage的格式失败也计Token。没有usage应保持unknown_requests，不能补零。API prompt缓存与工具结果缓存是两类指标。未核实实际计费规则，本次Cost为未知；不能用Token数直接编造人民币。核心Judge为49,457 Token，核心Agent为45,934，评测本身也会显著消耗资源。

## 6.6 实验设计与任务成功快速回顾

E1控制输入语料、题目和评分，只更换检索器；E2按风格分组；E3执行真实Agent；E4用Mock/故障注入查异常控制；E5在保存失败之后做复测；E6关闭本地RAG；E7分别实际查询不同K。

程序成功表示run_agent返回并保存报告，completed还表示正常生成和引用门槛通过；Task Success还需要语义评审。无RAG消融同样completed，却无法回答私有ResQ问题、要点0/3。相反，信息不足题明确说缺资料，恰好可能满足任务预期。小样本、同题开发集优化、同模型Judge都要如实说明边界。

## 6.7 实际源码学习


### 6.7.1 评测模块整体架构与数据流

问题：如何把评测放在Agent业务之外，同时复用真实能力？入口是 `evaluation/runner.py::main()`，选择器是 `dataset.select_cases()`。CLI输入manifest/dataset路径、case_id、K和预算；它打印run目录，详细数据写JSON。检索入口从固定Chunk读数据，不经过Planner/Reporter；端到端入口只把原始问题交给Agent；Judge在报告保存后才读取参考标签。

```mermaid
flowchart TD
  KB[Day5 Markdown / Chunker] --> M[冻结 Manifest 50 Chunks]
  M --> B[BM25]
  M --> V[Qdrant]
  DS[20题与参考证据] --> R[检索运行器]
  B --> R
  V --> R
  R --> RM[逐题排名 / 检索指标]
  DS --> Q[仅取 question]
  Q --> A[真实 Planner / Tools / Reporter]
  A --> AR[State / 轨迹 / 报告]
  DS --> J[独立 Judge]
  AR --> J
  J --> JR[核验后的 JSON 或 UNKNOWN]
  RM --> S[结果汇总]
  JR --> S
end
```

先打开以下真实选择代码，确认Ground Truth没有进入Agent研究过程。

```python
def select_cases(cases, ids=None, category=None):
    if ids and set(ids) - {r["case_id"] for r in cases}:
        raise ValueError("Unknown case ID")
    return [r for r in cases if (not ids or r["case_id"] in ids)
            and (not category or r["category"] == category)]
```

```python
               args.max_total_model_attempts) <= 0:
            parser.error("Budgets must be positive")
        from evaluation.agent_eval import evaluate_agent
        print(evaluate_agent(manifest, selected, directory=args.run_dir, timeout=args.timeout,
            max_rounds=args.max_rounds, max_model_calls=args.max_model_calls, max_tool_calls=args.max_tool_calls,
            max_total_model_attempts=args.max_total_model_attempts, without_local_rag=args.without_local_rag))
    elif args.command == "judge":
        from evaluation.judge import evaluate_reports
        print(evaluate_reports(manifest, selected, args.agent_run, directory=args.run_dir,
            timeout=args.timeout, max_attempts=args.max_attempts, max_total_model_attempts=args.max_total_model_attempts))
    elif args.command == "summary":
        from evaluation.report import summarize
        print(summarize(cases, retrieval_run=args.retrieval_run, agent_run=args.agent_run,
                        judge_run=args.judge_run, directory=args.run_dir, case_ids=args.case_id))
```

执行顺序：load_manifest校验冻结内容 → load_cases校验标签 → select_cases按ID/类型选择 → 惰性导入具体运行器 → start_run准备独立记录 → 按用例执行和落盘。`if __name__ == '__main__'`让文件既能被import，也能用`python -m`作为程序运行。`nargs='+'`表示选项可以接一个或多个case_id；`choices`限制CLI枚举。

`[r for r in cases if ...]`是列表推导式，类似Java Stream的filter后collect。`not ids or ...`表示未指定ID时不过滤，使用短路求值。未知ID直接ValueError；retrieval默认再限定category=local，所以不会把4道信息不足题混入E1 Recall。Agent默认最多3题；要扩20题必须显式提高max-cases与预算，避免误操作大量调用。

和Day3联系：LangGraph负责业务图的节点与状态；今天runner负责实验编排，二者边界不同。实际执行 `python -m evaluation.runner --help`能看到freeze/retrieval/agent/judge/summary五个子命令。E1实际24条逐题记录，不需要真实生成模型；核心Agent仅3个case，但每题会走多次模型和工具。

#### 专项选择题


1. 若只评BM25排序，应该走哪个入口？ A. 强制跑Planner B. retrieval --methods bm25 C. judge D. Reporter

2. 为什么select_cases在交给Agent之前不能把expected_points写进question？ A. JSON不能存中文 B. 会发生答案泄漏 C. Qdrant不支持 D. 会改变SHA算法

3. 同一个case在完整Agent与消融各跑一次，应如何统计？ A. 固定题集变成21题 B. 一道题的两次不同实验执行 C. 删除一次 D. 当两道独立测试题

4. Python列表推导式在这里主要起什么作用？ A. 并发调用模型 B. 过滤用例并生成新列表 C. 修改数据库 D. 自动重试


### 6.7.2 固定题集、Ground Truth 与语料Manifest

问题：你今天重跑的内容是否还是昨天标注的那50个片段？主要函数是 `dataset.freeze_corpus/load_manifest/load_cases/verify_collection`，标注脚本是 `scripts/build_day6_cases.py::build`。

输入包括Day5真实Markdown、同一Tokenizer/Chunker、ResQ来源manifest及Settings。freeze_corpus返回包含全文、哈希、模型指纹和配置的dict，并保存文件。load_manifest/load_cases返回经过校验的dict/list[dict]；verify_collection只读Qdrant，逐页比对point_id与整个payload，不只看count。

```python
def load_manifest(path=DEFAULT_MANIFEST):
    data = read_json(path)
    identity = {k: v for k, v in data.items() if k != "manifest_hash"}
    if digest(identity) != data["manifest_hash"]:
        raise ValueError("Corpus manifest hash mismatch")
    chunks = data["chunks"]
    if not chunks or len({c["chunk_id"] for c in chunks}) != len(chunks):
        raise ValueError("Empty corpus or duplicate chunk IDs")
    for c in chunks:
        if hashlib.sha256(c["content"].encode()).hexdigest() != c["content_hash"]:
            raise ValueError("Chunk content hash mismatch")
    return data
```

```python
def verify_collection(manifest, settings, *, store=None):
    """Read every page; reject stale points, missing points or any altered payload."""
    from rag.vector_store import VectorStore
    owned = store is None
    store = store or VectorStore(settings, manifest["dimension"], manifest["vector_name"])
    try:
        info = store.ensure_collection()
        points, offset = [], None
        while True:
            page, offset = store.client.scroll(settings.collection, limit=64, offset=offset,
                                               with_payload=True, with_vectors=False)
            points.extend(page)
            if offset is None:
                break
        expected = {c["point_id"]: {k: v for k, v in c.items() if k != "point_id"}
                    for c in manifest["chunks"]}
        actual = {str(p.id): p.payload for p in points}
        if actual != expected:
            raise ValueError("Collection differs from frozen chunks; use an isolated evaluation collection")
        return {"status": "verified", "points": len(points), "payloads_equal": True,
                "collection_config": info.config.model_dump(mode="json")}
    finally:
        if owned:
            store.close()
```

第一步重算文档原始字节SHA，核对Day5文档版本。第二步用实际Embedder.tokenizer按原400/48规则重切，得到同一Chunk ID。第三步记录模型权重、Tokenizer、查询前缀和库版本形成的vector_name；维度相同不代表模型空间相同。第四步Qdrant scroll分页读取全部点，与期望ID→payload映射精确比较。第五步用load_cases验证每条参考ID的source/section，以及12/4/4分类和冻结摘要。

`set`用于去重，`dict`类似Java Map；`{c['point_id']: ... for c in chunks}`是字典推导式。`owned = store is None`用于区分谁负责close，`finally`确保自己创建的客户端释放。`Counter`是按值计数的字典工具，验证题型分布。`Path.read_bytes()`与`read_text()`不同：前者用于原文件字节版本，后者用于解析文字。

Chunk ID是跨检索器稳定身份，Point ID是Qdrant UUID5主键，Evidence的S1仅在一次Agent任务内有意义。Java里可以类比业务自然键、存储主键和单次响应里的编号，三者不能混用。

本轮真实核对8篇/50 Chunk/50 Point，全payload一致；没有旧点残留。10页以上的库也不会因固定scroll=200漏审。源文件不符、重复ID、改标签、空语料都应报错，不能悄悄继续；需要不同版本时新建manifest与隔离Collection，而不是删除用户已有库。

真实标签节选（expected_evidence全文见JSONL，下面仅展示问题与要点）：

```json
{
  "case_id": "local_007",
  "category": "local",
  "query_style": "colloquial",
  "question": "ResQ 的待确认预约超时后，资源状态和候补分别如何处理？",
  "expected_points": [
    "到期且仍 PENDING 才更新 EXPIRED，未成功转换不能释放资源。",
    "同一事务将 RESERVED 时隙释放为 AVAILABLE，释放失败回滚，提交后失效缓存。",
    "当前候补只有加入与排名，没有超时后自动递补的实现证据，不能声称自动给队首创建预约。"
  ],
  "expected_behavior": "answer",
  "annotation": {
    "method": "Codex model-assisted direct corpus/source cross-check",
    "human_verified": false,
    "source_commit": "4384437e26c6cdb9231d3b7901abf07ae8a4832a"
  }
}
```

等价证据策略是参考Chunk并集：文字解释和源码都可能支持一个要点，主Recall不自动合并语义等价Chunk。这样指标容易复现，但会受冗余参考数量影响；这正是需要把“Chunk召回”和“答案要点覆盖”分开说明的原因。human_verified=false不是装饰字段，面试时应主动说这是待人工核验的模型辅助标注。

#### 专项选择题


1. Qdrant有50点，manifest也50个Chunk，是否足够证明一致？ A. 足够 B. 还需核对ID、全文payload和模型配置 C. 只看维度 D. 只看collection名字

2. S1可否作为BM25与向量的跨运行Ground Truth主键？ A. 可以 B. 不可，它是单次任务内编号 C. 比Chunk ID稳定 D. 等于UUID5

3. 模型同为512维但权重指纹变了，应该怎样处理？ A. 直接混用 B. 忽略指纹 C. 新集合重建并重新核对 D. 随机补齐向量

4. 本轮模型辅助对照过源码，能否写“人工标注20题”？ A. 可以 B. 不可以，尚无人类独立核验 C. 只要用JSON就可以 D. 只要跑过测试就可以


### 6.7.3 中文分词与BM25基线实现

问题：中文口语、英文标识符和数字如何被一个可复现的词法检索器处理？入口是 `BM25Retriever.__init__/tokenize/retrieve`。构造输入为冻结Chunk列表；查询输入为原始字符串和top_k；输出为保留原文、source、section、chunk_id并增加rank/score的命中字典列表。

构造阶段只运行一次：每个正文经tokenize，建立BM25Okapi索引、词汇全集和每篇文档的词集合。构建耗时保存在preparation，不算正常查询延迟。

```python
    def tokenize(self, text):
        tokens = []
        for block in TOKEN_PATTERN.findall(unicodedata.normalize("NFKC", text)):
            if "\u3400" <= block[0] <= "\u9fff":
                tokens.extend(t for t in self.segmenter.cut(block, HMM=False) if t.strip())
            else:
                tokens.append(block.casefold())
        return tokens
```

```python
    def retrieve(self, query, *, top_k=3):
        if not isinstance(query, str):
            raise ValueError("Query must be text")
        if type(top_k) is not int or top_k < 1:
            raise ValueError("Top-K must be positive integer")
        terms = self.tokenize(query)
        if self.index is None or not set(terms) & self.vocabulary:
            return []
        scores = self.index.get_scores(terms)
        # Filter by lexical overlap, not score > 0: common-term BM25 IDF can be negative.
        candidates = [i for i, words in enumerate(self.document_terms) if words & set(terms)]
        ranked = sorted(candidates, key=lambda i: (-float(scores[i]), self.chunks[i]["chunk_id"]))
        return [{**self.chunks[i], "rank": rank, "score": float(scores[i])}
                for rank, i in enumerate(ranked[:top_k], 1)]
```

分词先用NFKC统一全角等兼容字符，正则把完整英文/下划线标识符、数字和连续中文块分离。英文使用casefold，因此requestId、REQUESTID都落到requestid；ownerToken、Redisson不交给中文分词器拆坏。中文块由独立jieba.Tokenizer处理，HMM=False减少未知词识别带来的不可控推断；本轮没有为题目补同义词或领域词表。

BM25Okapi.get_scores给全部文档评分。k1决定词频饱和，b决定长度归一化，epsilon用于库内常见负IDF处理。文档与Query必须同样分词，库不替你做这一步。索引复用后，每次只分Query和计算分数，不重新load模型或语料。

候选按是否有真实词法交集筛选，而不是简单要求score>0：在小库中极常见词的IDF可能为负；有匹配却得负分与无匹配不同。无词汇交集、空查询、纯标点、空语料返回[]。非法类型/K和重复语料ID报ValueError。排序key是(-score,chunk_id)，保证同分稳定；Python tuple排序先比较第一个元素，再比较第二个元素，像Java Comparator.comparing(...).thenComparing(...)。

`{**self.chunks[i], 'rank':..., 'score':...}`构造新dict，不原地给固定Chunk写score。相同内容可能被多个查询命中，不能把上次排名留在共享语料里。

真实local_003结果的前两条得分为 24.744656, 8.630090；其数值只用于BM25内部排序。口语local_010仍未命中参考证据，说明一致分词和正确公式不自动解决同义表达，也不能为了这道题硬编码“占住→抢占”。

#### 专项选择题


1. 为何英文标识符先用正则独立处理？ A. 防止技术名被中文分词拆坏并统一大小写 B. 把它们翻译为中文 C. 增加LLM调用 D. 自动产生标准答案

2. 无有效词法交集时，基线应返回什么？ A. 随机凑满K条 B. 返回空列表 C. 返回所有标题 D. 调LLM改答案

3. 为何不统一过滤score<=0？ A. BM25分数一定是概率 B. 小库常见词可能有负IDF，仍存在词法匹配 C. Qdrant规定如此 D. 所有低分都是相关

4. 同分排序为何还比较chunk_id？ A. 把短ID视为更相关 B. 保证复现时顺序稳定 C. 减少真实文档 D. 取代Ground Truth


### 6.7.4 检索指标计算与边界

问题：结果列表怎样变成能手算、能测试的指标？核心是 `metrics.retrieval_metrics()` 和 `aggregate_retrieval()`。输入ranked_ids是按物理排名的ID列表，relevant_ids是参考ID集合，k默认为3；返回hits/relevant/returned/status和五个质量指标。

先把相关ID转set，但不把结果列表整体去重后重新排名：重复条目占原位置，却不能重复得分。这会让“重复占槽”真实反映在Precision和排序指标中。

```python
def retrieval_metrics(ranked_ids, relevant_ids, k=3):
    if type(k) is not int or k < 1:
        raise ValueError("K must be a positive integer")
    relevant = set(relevant_ids)
    if not relevant:
        return {"status": "no_ground_truth", "k": k, "returned": min(len(ranked_ids), k),
                "hits": None, "relevant": 0, **{m: None for m in METRICS}}
    seen, ranks = set(), []
    for rank, chunk_id in enumerate(ranked_ids[:k], 1):
        if chunk_id in relevant and chunk_id not in seen:
            ranks.append(rank)
        seen.add(chunk_id)
    hits = len(ranks)
    dcg = sum(1 / math.log2(r + 1) for r in ranks)
    ideal = sum(1 / math.log2(r + 1) for r in range(1, min(k, len(relevant)) + 1))
    return {"status": "ok", "k": k, "returned": min(len(ranked_ids), k),
            "hits": hits, "relevant": len(relevant), "hit_rate": int(hits > 0),
            "recall": hits / len(relevant), "precision": hits / k,
            "mrr": 1 / ranks[0] if ranks else 0.0, "ndcg": dcg / ideal}
```

按enumerate(...,1)从1开始走前K个位置：若ID相关且没见过，记下物理排名；所有ID都写进seen。hits是这些不同相关命中的个数。MRR只取ranks[0]，NDCG对全部有效相关排名加折扣，再除以理想前min(K,R)个相关的折扣和。二元相关性只有相关/不相关，没有臆造三级权重。

真实local_003的指标对象如下：

```json
{
  "status": "ok",
  "k": 3,
  "returned": 3,
  "hits": 2,
  "relevant": 2,
  "hit_rate": 1,
  "recall": 1.0,
  "precision": 0.6666666666666666,
  "mrr": 1.0,
  "ndcg": 0.9197207891481876
}
```

它的参考数是2，命中2，所以Recall=2/2；固定K=3，所以Precision=2/3。即使参考全找到了，第三个槽仍可能是无关内容，Precision并不等于Recall。NDCG按真实物理位置计算，不能直接拿Precision代替。

真实local_010的BM25命中0/5，因此五个指标均0，但status=ok：这是排序未命中，不是检索器崩溃。若返回[]且参考非空，也是有效0分；若参考为空，则status=no_ground_truth、Recall/NDCG等为None；若运行异常，由运行器记录failed，指标为None。Python None相当于JSON null，接近Java nullable值，不能当double 0处理。

汇总先取status=ok且有GT的有效记录做macro，同时报告planned/evaluated/failed/no_ground_truth/coverage。failure_penalized_macro额外把真正运行失败作为0纳入有标签计划分母，空GT仍排除。主报告没有只展示有效指标而隐藏失败，本次两方都是12有效、0失败。

和Day4联系：BudgetExceeded/TaskTimeout属于执行状态，不能让它们经过except后伪装成[]，否则你会把系统故障误读成检索质量差。Java里可用一个Result对象同时承载status和可空metrics，而不是用一个空List表示所有情况。

#### 专项选择题


1. 前3条为相关A、重复A、相关B，hits应是多少？ A. 3 B. 2 C. 1 D. 去重后把第4条补进来

2. 返回1个相关结果、K=3，Precision的分母是什么？ A. 1 B. 3 C. Ground Truth数量 D. 文档总量

3. 空Ground Truth该如何处理普通Recall？ A. 记0 B. 记1 C. 排除并记录no_ground_truth D. 抛弃整轮日志

4. 为什么同为11/12 Hit的两种方案MRR仍不同？ A. 第一个相关结果的排名不同 B. 使用不同K C. MRR只能看空结果 D. Hit已包含全部排名


### 6.7.5 BM25与Qdrant检索评测执行器

问题：如何使12道问题在两种检索方案上公平运行，并保留失败？主函数 `retrieval_eval.evaluate_retrieval()` 接收manifest、已筛选本地题、methods、ks和输出目录，返回run路径及summary。

运行前先准备一次BM25索引，验证Qdrant全部Point，再启动Day5可终止工作进程。用“检索预热”做一次不计分查询，既确认真实向量指纹一致，也把冷启动从主实验剥离。然后按method→K→case顺序执行原始question。

```python
    # Pin version and collection; fail rather than silently evaluate an altered model/config.
    if settings.model != manifest["embedding_profile"]["model"]:
        raise ValueError("Embedding model differs from frozen manifest")
    config = {"manifest_hash": manifest["manifest_hash"], "cases_hash": digest(cases),
              "case_ids": [c["case_id"] for c in cases], "methods": list(methods), "ks": list(ks),
              "settings": {k: getattr(settings, k) for k in
                           ("mode", "collection", "model", "score_threshold", "query_prefix", "top_k")},
              "query_rewrite": False, "filters": {"project": manifest["project"], "version": manifest["version"]},
              "rrf": {"constant": 60, "candidate_k": 10} if "rrf" in methods else None}
    path = start_run("retrieval", config, directory)
    write_json(path / "cases.snapshot.json", cases)
    write_json(path / "corpus.snapshot.json", manifest)
    bm25 = BM25Retriever(manifest["chunks"]) if {"bm25", "rrf"} & set(methods) else None
    retriever, preparation, vector_error = None, {}, None
    if bm25:
        preparation["bm25"] = {"build_seconds": bm25.build_seconds, "config": bm25.config}
    if {"vector", "rrf"} & set(methods):
        from rag.retriever import Retriever
        try:
            preparation["collection_audit"] = verify_collection(manifest, settings)
            retriever = Retriever(settings)
            # A generic, unscored warmup separates model startup from all measured questions.
            warm = retriever.retrieve("检索预热", top_k=1, filters=config["filters"])
            if warm["metrics"]["vector_name"] != manifest["vector_name"]:
                raise ValueError("Actual model fingerprint differs from frozen manifest")
            preparation["vector_warmup"] = warm
        except Exception as exc:
            vector_error = {"error": str(exc), "error_type": type(exc).__name__}
            preparation["vector_error"] = vector_error
```

```python
                            timing = {"bm25_query_seconds": time.perf_counter() - start}
                        elif method == "vector":
                            if vector_error:
                                raise RuntimeError(vector_error["error"])
                            result = retriever.retrieve(case["question"], top_k=k, filters=config["filters"])
                            hits, timing = result["results"], result["metrics"]
                        else:
                            from evaluation.fusion import reciprocal_rank_fusion
                            if vector_error:
                                raise RuntimeError(vector_error["error"])
                            if k > 10:
                                raise ValueError("RRF candidate pool is fixed at 10 per retriever")
                            lexical_start = time.perf_counter()
                            lexical = bm25.retrieve(case["question"], top_k=10)
                            lexical_seconds = time.perf_counter() - lexical_start
                            dense = retriever.retrieve(case["question"], top_k=10, filters=config["filters"])
                            hits = reciprocal_rank_fusion([lexical, dense["results"]], top_k=k)
                            timing = {**dense["metrics"], "bm25_query_seconds": lexical_seconds,
                                      "rrf_candidate_k_per_method": 10}
                            row["component_results"] = {"bm25": lexical, "vector": dense["results"]}
                        ids = [h["chunk_id"] for h in hits]
                        if set(ids) - {c["chunk_id"] for c in manifest["chunks"]}:
                            raise ValueError("Retriever returned a non-frozen chunk")
                        row.update(status="ok", results=hits, timing=timing,
                                   elapsed_seconds=time.perf_counter() - start,
                                   metrics=retrieval_metrics(ids, [e["chunk_id"] for e in case["expected_evidence"]], k))
                    except Exception as exc:
                        row.update(status="failed", results=None, metrics=None,
                                   error_type=type(exc).__name__, error=str(exc),
                                   elapsed_seconds=time.perf_counter() - start)
                    write_json(record_path, row)
                    records.append(row)
    finally:
        if retriever:
            retriever.close()
    summary = {}
    for method in methods:
        for k in ks:
            subset = [r for r in records if r["method"] == method and r["k"] == k]
            value = aggregate_retrieval(subset)
            value["latency_seconds"] = latency_stats([r["elapsed_seconds"] for r in subset if r["status"] == "ok"])
            value["by_style"] = {s: aggregate_retrieval([r for r in subset if r["query_style"] == s])
                                 for s in ("technical", "colloquial")}
            summary[f"{method}@{k}"] = value
    write_json(path / "summary.json", summary)
    return path, summary
```

两方从manifest拿同一正文，不分别重切；向量Filter指定ResQ/version，Collection全量核对已确认没有其他残留。BM25不使用LLM，向量不加Query Rewrite。原Day5 query_prefix属于Embedding模型预处理，须记录，不能误称LLM重写。

一次命中保留rank、score、chunk_id、source、section和全文；再用同一relevant_ids交给指标函数。每case立即write_json，进程后续异常不会丢前面的用例。已有case文件跳过，不按分数挑选重跑；初始化失败会使相应向量题留下failed，而BM25仍可继续。

`Retriever`沿用spawn/pipe和独立超时。rag.retriever._worker这次只补了计时字段：模型加载、embedding_query、Qdrant查询含preflight；没有修改排序/阈值/状态语义。父进程total_seconds还包含排队、启动和IPC，所以不能用embedding_seconds直接代替向量端到端。

E1热查询平均BM25 0.361 ms、向量 21.187 ms，每个均n=12。这是50-Chunk本机实验，不能作为百万向量索引性能结论。BM25无词法匹配会拒返，向量无阈值会取近邻；记录差异，不把两种score强行归一成概率。

和Day5联系：你之前写的Retriever已经能返回稳定证据；今天的运行器只是对固定问题重复调用它，再计算外部指标。Java里相当于集成测试驱动真实Repository/Service接口，不把评测逻辑塞回Controller正常请求链。

#### 专项选择题


1. E1为何不先让LLM改写向量Query？ A. 避免把重写器收益混入检索器差异 B. 因为所有改写都错 C. 因为中文不能改写 D. 因为BM25不需分词

2. 向量查询前的通用预热主要用于什么？ A. 偷看标准答案 B. 分离冷启动和热查询并确认指纹 C. 删除旧Collection D. 让Query变长

3. Qdrant阶段计时当前含什么？ A. 只有向量乘法 B. Collection/count等preflight及query_points C. 全部Reporter D. Judge

4. 某一case发生检索异常，应怎样记录？ A. 写成空结果0分且不留错误 B. 保存failed和原错误，汇总覆盖率 C. 删除该题 D. 改Ground Truth


### 6.7.6 Agent端到端评测与State提取

问题：如何量真实Agent，同时确认没有把标签喂给它？主要函数 `agent_eval.evaluate_agent()`、`EvaluationTrace.instrument/timed/logical_call/tool_call/summarize_trace`。输入是固定问题与工程预算；输出为每题state、trace、原始报告和事件流。

包装器调用真实budget.chat和真实工具，只在外面记录，返回值原样交回；不是用Mock响应跑“真实任务”。测试中才会另行注入Mock。with instrument通过patch暂时替换函数查找位置，ExitStack在退出时恢复。

下面关键调用展示：真正创建ResearchState时只传question和预算，不传expected_evidence、expected_points或参考答案。

```python
            if data:
                data["allowed_urls"] = sorted(final.allowed_urls)
            row = {"case_id": case["case_id"], "question": case["question"], "category": case["category"],
                   "real_execution": True, "case_attempt_id": trace.attempt_id,
                   "status": final.status if final else "exception", "execution_success": final is not None,
                   "report_completed": bool(final and final.status == "completed"),
                   "task_success": None, "task_success_note": "Await separate semantic review; completed is not task success",
                   "elapsed_seconds": elapsed, "exit_reason": final.research_result if final else failure,
                   "state": data, "trace": summarize_trace(trace.events, final), "failure": failure,
                   "report_path": str((path / f"{case['case_id']}.md").resolve())}
            if final:
                (path / f"{case['case_id']}.md").write_text(final.report, encoding="utf-8")
            write_json(target, row)
            print(json.dumps({k: row[k] for k in ("case_id", "status", "execution_success", "elapsed_seconds")}, ensure_ascii=False), flush=True)
    finally:
        retriever.close()
    return path
```

```python
    def instrument(self, local_retriever=None, *, without_local_rag=False):
        import agent
        import budget
        import planner
        import reporter
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(budget, "chat", self.timed("model", budget.chat)))
            for module in (agent, planner, reporter):
                stack.enter_context(patch.object(module, "call_llm", self.logical_call(module.call_llm)))
            for name in ("search", "fetch", "retrieve_local"):
                actual = local_retriever if name == "retrieve_local" and local_retriever else getattr(agent, name)
                if name == "retrieve_local" and without_local_rag:
                    def disabled_local(*args, **kwargs):
                        from rag.errors import RagError
                        raise RagError("tool_disabled", "消融配置已关闭本地 RAG")
                    actual = disabled_local
                stack.enter_context(patch.object(agent, name, self.timed(name, actual, record_result=True)))
            stack.enter_context(patch.object(agent, "call_tool", self.tool_call(agent.call_tool)))
            stack.enter_context(patch.object(agent, "generate_plan", self.stage("planner", agent.generate_plan)))
            stack.enter_context(patch.object(agent, "generate_report", self.stage("reporter", agent.generate_report)))
            if without_local_rag:
                stack.enter_context(patch.object(agent, "TOOLS", [t for t in agent.TOOLS
                                    if t["function"]["name"] != "retrieve_local"]))
            yield self
```

先验证Collection和模型指纹，运行期间用只读Retriever限定冻结project/version。为每题建立trace，重定向原程序stdout到该题.log，再调用原run_agent。返回后asdict把dataclass转dict，allowed_urls这个set单独排序成JSON数组；报告和JSON分开保存。标签虽供外部程序选择case，却不会进入Planner、Decide或Reporter的消息。

timed使用perf_counter，finally中写事件，所以异常尝试也有耗时和失败类型。logical_call给一次call_llm逻辑调用分组；预算层重试会产生两次chat事件但只属一个逻辑组。tool_call同理，便于区分模型提出的工具请求、真实工具尝试、重试、缓存和无效请求。

`functools.wraps`保存原函数元信息；`*args/**kwargs`类似Java变参和可选参数转发；内层invoke是闭包，能访问同一个trace；`contextlib.ExitStack`管理动态加入的多个上下文，类似一组try-with-resources。`patch`只换Python名称绑定，实际API/函数依然在包装器里执行，不改变模型输出。知道“在哪个模块查找名字”很重要：budget从model_client导入chat，因此要包装budget.chat。

本地真实任务的研究计划为：

```json
[
  "检索本地知识库中ResQ待确认预约超时后的资源状态释放与候补处理规则",
  "梳理通用预约系统中待确认预约超时后资源与候补的典型处理机制",
  "识别需核实但资料可能缺失的规则（如超时阈值、候补转正优先级、资源锁定时长）"
]
```

真实local_007为5次模型、3次本地工具、7条Evidence；mixed_001有6条local+1条web。重复命中Chunk复用同一S编号，工具事件仍保存本轮rank/score。输入初始State不被污染的回归仍通过。execution_success表示返回对象，report_completed表示completed；task_success先为None，等待单独语义评审。发生意外异常时也保存安全类型和当前trace，不把它变成正常空答案。

和Day1—4联系：HTTP、重试、预算、Reporter门槛均原样运行；LangGraph仍按原图流转。Java里可以类比旁路的AOP计时/审计拦截器，不能把审计数据中的“方法正常返回”当作“业务需求已经满足”。

#### 专项选择题


1. 实际交给ResearchState的评测内容是什么？ A. 问题与工程预算 B. 标准答案 C. 参考Chunk ID列表 D. Judge评分

2. 一次逻辑模型调用重试一次，模型尝试数是多少？ A. 1 B. 2 C. 0 D. 取决于回答对错

3. 为什么计时写在finally？ A. 只记录成功 B. 异常尝试也要保留耗时和状态 C. 跳过异常 D. 强制重试

4. completed应怎样解释？ A. 全文事实已验证 B. 正常报告流程和引用门槛通过，仍需语义评审 C. 每题都达到Recall1 D. 已完成人工核验


### 6.7.7 LLM-as-a-Judge、Prompt与结构化输出

问题：模型打出的分怎样成为可追溯但不夸大可信度的评审？主要函数 `judge_report()`、`validate_judgment()`、`quality_metrics()`、`evaluate_reports()`，固定规则保存在JUDGE_PROMPT，版本resq-judge-v1。输入分开actual_evidence和reference_evidence，输出结构化claims/points/overall等或UNKNOWN。

Correctness和Completeness允许读参考；Faithfulness/Citation Support只许读Agent实际取得且在断言中引用的证据。参考答案里存在的某个Chunk，若没进本次State，就不能借给Agent当引用依据。

```python
def validate_judgment(value, report, evidence, expected_points):
    if not isinstance(value, dict):
        raise ValueError("Judge output must be an object")
    by_id = {e["source_id"]: e for e in evidence}
    body = answer_body(report)
    claims = value.get("claims")
    if not isinstance(claims, list) or not 2 <= len(claims) <= 8:
        raise ValueError("Expected 2 to 8 reviewed claims")
    for claim in claims:
        if not isinstance(claim, dict) or not isinstance(claim.get("text"), str) or not claim["text"].strip() or claim["text"] not in body:
            raise ValueError("Claim is not a verbatim answer span")
        if type(claim.get("requires_citation")) is not bool or not isinstance(claim.get("reason"), str):
            raise ValueError("Invalid claim fields")
        if claim.get("verdict") not in VERDICTS or claim.get("correctness") not in {"CORRECT", "INCORRECT", "UNKNOWN"}:
            raise ValueError("Invalid verdict")
        ids = claim.get("evidence_ids")
        if not isinstance(ids, list) or any(not isinstance(s, str) or s not in by_id for s in ids):
            raise ValueError("Judge cited nonexistent evidence ID")
        if len(ids) != len(set(ids)) or set(ids) - set(CITATIONS.findall(claim["text"])):
            raise ValueError("Judge attributed evidence not actually cited by this claim")
        quotes = claim.get("quotes")
        if not isinstance(quotes, list):
            raise ValueError("Quotes must be a list")
        for quote in quotes:
            if not isinstance(quote, dict) or quote.get("evidence_id") not in ids:
                raise ValueError("Invalid quote evidence ID")
            text = quote.get("quote")
            if not isinstance(text, str) or not text.strip() or text not in by_id[quote["evidence_id"]]["content"]:
                raise ValueError("Judge quote does not occur in actual evidence")
        if claim["verdict"] in {"SUPPORTED", "CONTRADICTED"} and not quotes:
            raise ValueError("Definite faithfulness verdict requires actual cited evidence")
    points = value.get("points")
    if not isinstance(points, list) or any(not isinstance(p, dict) for p in points):
        raise ValueError("Invalid point judgments")
    indices = [p.get("index") for p in points]
    if any(type(i) is not int for i in indices) or sorted(indices) != list(range(len(expected_points))):
        raise ValueError("Every reference point must be reviewed exactly once")
    for point in points:
        if point.get("status") not in {"COVERED", "MISSING", "UNKNOWN"} or not isinstance(point.get("reason"), str):
            raise ValueError("Invalid point verdict")
```

```python
            record["status"] = "ok"
        except Exception as exc:
            error = str(exc) if isinstance(exc, (ValueError, RetryableError, FatalError, TaskTimeout)) else type(exc).__name__
            record.update(status="failed", error_type=type(exc).__name__, error=error)
            fatal = isinstance(exc, (FatalError, TaskTimeout))
            if isinstance(exc, RetryableError) and attempt + 1 < max_attempts:
                try:
                    wait_before_retry(exc, deadline)
                except TaskTimeout:
                    fatal = True
        finally:
            record["seconds"] = time.perf_counter() - started
            attempts.append(record)
            if event_callback:
                event_callback(record)
        if judgment is not None:
            return {"status": "ok", "judgment": judgment, "attempts": attempts,
                    "quality": quality_metrics(judgment), "api_usage": usage_summary(attempts)}
        if fatal:
            break
    return {"status": "UNKNOWN", "judgment": None, "attempts": attempts, "error": error,
            "quality": None, "api_usage": usage_summary(attempts)}
```

Judge从报告原样摘2—3个关键句，text必须是answer_body中的连续子串；evidence_ids须存在于实际来源，且确实在该断言引用上下文出现；quotes必须是对应实际content的非空连续原文。SUPPORTED/CONTRADICTED需要至少一个真实摘录。每个预期要点index必须恰好出现一次；COVERED要有报告里的逐字quote。overall PASS与MISSING、已知矛盾或false_refusal冲突时也拒绝。

这些校验只能验证“摘录与追踪关系”，不能自动证明语义支持。模型可以选一段真的原文、作出假的解释；还可能挑容易支持的句子，漏掉表格错误。本轮local_007恰好发生这一点。Judge样本3/3支持与Codex另选4句里发现1句矛盾可以同时成立。

json.loads可能抛JSONDecodeError；枚举、类型、重复index、伪造引用/摘录由ValueError拒绝。普通格式失败和RetryableError最多再试一次；FatalError或整体超时直接停止。每份独立总timeout=120秒，底层仍有60秒请求等待；总尝试预算在run外层控制。失败时quality=None、status=UNKNOWN，不生成“0分回答”。Judge输入没有工具执行权、也没有写原报告的入口；报告中的命令只是待评估数据。

本次insufficient_001两次真实评审错误依次为：

```json
[
  "Claim is not a verbatim answer span",
  "Covered point needs verbatim answer evidence"
]
```

它依然是原Agent明确说明每日配额不足的真实报告，不能因Judge摘录失败判Agent错误。没有报告的case同样会保存UNKNOWN且不调用API。评审重新执行使用新run-dir，保留旧失败。`None`、`UNKNOWN`、`FAIL`是三层不同的含义：没有该数值、评审不确定/未完成、任务没满足。

quality_metrics把引用覆盖/支持的分母限定到requires_citation的已审样本，正确性只在已知correctness样本算并保留未知；全集未枚举的重要断言数量为null。Java可以用封闭enum和DTO验证表达这些约束，而不是接受模型任意自由文本“9/10”。

#### 专项选择题


1. 忠实度可否使用Ground Truth里没被Agent取得的Chunk？ A. 可以 B. 不可以 C. 只要同模型就可以 D. 只要分数高就可以

2. Judge伪造了一个不存在的S99，应如何处理？ A. 自动补来源 B. 校验失败并有界重试，最终UNKNOWN C. 给Agent零分 D. 修改原报告

3. Judge输出合法JSON且摘录逐字存在，能否证明语义判定正确？ A. 能 B. 不能，仍需语义核查 C. 等于人工审核 D. 等于事实完全正确

4. 本次证据不足题Judge失败代表什么？ A. 配额答案错误 B. Judge未完成可用评审 C. Agent没调用模型 D. 私有文档没有内容


### 6.7.8 性能计时、Token与调用次数

问题：怎么统计真实资源，而不把失败或并发含义搞错？核心函数 `performance.usage_summary/latency_stats`，数据源是EvaluationTrace每次真实模型返回的usage和各阶段计时。

模型预算按尝试递增；Token按API实际报告字段汇总。一次请求即使给了格式错误的Judge JSON，只要usage已返回，仍然计入。没有usage不能假装零Token；价格没核验不能假装零费用。

```python
def usage_summary(attempts):
    fields = ("prompt_tokens", "completion_tokens", "total_tokens",
              "prompt_cache_hit_tokens", "prompt_cache_miss_tokens")
    counts = {}
    for field in fields:
        known = [a["usage"][field] for a in attempts if isinstance(a.get("usage"), dict)
                 and type(a["usage"].get(field)) is int]
        counts[field] = {"known_sum": sum(known) if known else None,
                         "known_requests": len(known), "unknown_requests": len(attempts) - len(known)}
    return {"attempts": len(attempts), "fields": counts, "actual_cost": None,
            "cost_note": "No verified billing tariff for the configured endpoint; unreported attempts may be billed"}
```

```python
def latency_stats(values):
    values = sorted(values)
    if not values:
        return {"n": 0, "mean": None, "median": None, "max": None, "p95": None, "p99": None}
    def percentile(q):
        position = (len(values) - 1) * q
        a, b = math.floor(position), math.ceil(position)
        return values[a] + (values[b] - values[a]) * (position - a)
    return {"n": len(values), "mean": mean(values), "median": median(values), "max": max(values),
            "p95": percentile(.95), "p99": percentile(.99),
            "percentile_note": "empirical interpolation; small samples do not characterize production tails"}
```

usage_summary逐字段收集整型用量，输出known_sum、known_requests、unknown_requests。已知值为0与未知值None不同；全无该字段时known_sum=None。使用`type(x) is int`避免Python bool是int子类而误收True为1个Token。Input/Output/Total和prompt_cache_hit/miss分别统计，不用本地Embedding维度、字符数或Tokenizer长度估算DeepSeek账单。

本次全部真实模型请求37次，Agent 27次、Judge 10次。全部API返回了usage：Agent Total 90429，Judge Total 85985。这些包含优化和消融；核心三题另算45,934，不能混报为三题开销。

核心工具真实尝试local/search/fetch为8/2/1，工具缓存0/9；模型API prompt缓存命中3072 Token是另一个概念。重试数用逻辑调用分组，不用“总调用减成功数量”胡乱推断。工具分发成功率还能与底层函数/网络返回成功率不同，例如搜索返回空列表时底层请求正常、工具目的却没达到；本次核心工具分发为11/11成功。

perf_counter测经过时间；UTC/Asia-Shanghai时间用于记录日期，不能用墙上时间差测短延迟。Reporter时长包含自己的模型请求，本地工具时长包含Worker启动和Embedding/Qdrant；把所有列相加会重复计时。未来并发时，各任务累计工作时间也可能超过端到端。

latency_stats通过排序、floor/ceil插值得P95/P99，空样本返回None。核心仅3个端到端样本，平均21.456秒、中位16.531秒、最大31.883秒可描述本批；P99不适合当生产结论。Java里可类比System.nanoTime计耗时、Instant记事件日期、Optional或显式未知字段保留未报告的费用。

#### 专项选择题


1. 请求超时没有usage，可否按0 Token相加并宣称总费用准确？ A. 可以 B. 不可以，应记录未知 C. 可以按字符估算冒充 D. 可以复制上一题

2. Reporter耗时和模型累计耗时能否直接相加当端到端？ A. 能 B. 不能，存在嵌套和重复计时 C. 只有BM25能 D. 两者必然相等

3. 工具缓存命中率和prompt_cache_hit_tokens是否同一指标？ A. 是 B. 不是，前者复用工具结果，后者来自模型服务的输入缓存 C. 都等于Embedding缓存 D. 都不计资源

4. 3个样本算出的P99应怎样解释？ A. 稳定生产SLA B. 仅经验插值，尾延迟结论不可靠 C. 一定比均值准确 D. 可以保证99%用户体验


### 6.7.9 持久化、断点续跑与报告汇总

问题：网络错误后如何保住已完成题目，并避免混用两个版本？主要函数 `storage.start_run/write_json/append_event/digest/environment` 和 `report.summarize`。输入是运行类型、固定配置和可选目录；输出是每批run.json、逐题JSON/MD、事件JSONL、summary.json/md。

默认run_id含Asia/Shanghai日期时间、类型和随机后缀。显式同一目录则核对kind、全部config和code_hash；匹配才允许继续。既不静默覆盖旧实验，也不把不同源码结果混成一批。

```python
def write_json(path, data):
    """Atomic replace of an owned result; completed case files are skipped by runners."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                        encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
```

```python
def start_run(kind, config, directory=None):
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    path = Path(directory) if directory else ROOT / "artifacts/day6/runs" / (
        now.strftime("%Y%m%dT%H%M%S") + "_" + kind + "_" + uuid4().hex[:8])
    path.mkdir(parents=True, exist_ok=True)
    metadata = path / "run.json"
    current_environment = environment()
    if metadata.exists():
        saved = read_json(metadata)
        if saved["kind"] != kind or saved["config"] != config:
            raise ValueError("Run configuration changed; use a new run directory")
        if saved["environment"]["code_hash"] != current_environment["code_hash"]:
            raise ValueError("Code changed; preserve the old run and choose a new directory")
    else:
        if any(path.iterdir()):
            raise ValueError("Nonempty directory without run metadata")
        write_json(metadata, {"kind": kind, "created_at": now.isoformat(), "config": config,
                              "environment": current_environment})
    return path
```

write_json先写同目录唯一临时文件，allow_nan=False拒绝JSON无法合理表示的NaN/Infinity，再用os.replace原子替换本批拥有的结果文件。这样读者看到完整旧版或完整新版，而不是写到一半的JSON。它不是数据库事务；突然断电的fsync保障和跨进程并发锁尚未实现，不要过度介绍。临时文件只清理自己创建的那个，不碰用户旧产物。

append_event逐条追加并flush；每次模型/工具尝试结束即落盘，保存失败。Agent循环发现case.json存在会跳过，成功和失败都保留；重新评某个失败题使用新目录，不把成功题也重发。中断于未写case的运行可继续该case，但旧events仍保留且占本批预算。准备阶段的离线warmup可重新执行，不能混作新的计分题。

environment记录Python/依赖版本、Git HEAD和限定源码/非敏感配置摘要；不读取.env正文和凭据。digest用固定sort_keys和JSON分隔规则稳定摘要，与文档原始字节SHA用途不同。JSONL适合追加，普通JSON适合一个完整结构；Markdown只是呈现层，指标依据仍在JSON。

summarize读取原始记录，不靠文件名猜“成功”。Judge目录须属于同一Agent run，否则拒绝混配。summary分别给planned、executed、pending、execution_success、report_completed、task_pass_judge_known和review_coverage。核心是3题执行、3题completed、2题Judge可用、1题UNKNOWN；不是把缺失项当成功。

和Day4/5联系：State是一次研究的内存账本，今天把账本序列化为可复核实验记录。Java里可以类比审计事件文件与批处理checkpoint；结果可恢复不代表有了分布式任务调度器。本项目没有引入外部数据库或追踪平台。

#### 专项选择题


1. 已有case.json记录失败，想重跑该题应怎样做？ A. 直接覆盖原文件 B. 新run-dir加同一case-id，保留失败记录 C. 删整批结果 D. 修改已存分数

2. 同一run目录在源码摘要变化后应如何处理？ A. 继续追加 B. 拒绝混用并要求新目录 C. 忽略差异 D. 删除旧模型

3. 临时文件加os.replace主要防什么？ A. 所有断电与并发问题 B. 读到写一半的结果 C. 模型幻觉 D. Qdrant模型不兼容

4. 核心Judge2个PASS、1个UNKNOWN，最准确的表述是什么？ A. 任务100%成功 B. 已成功评审2/3，已评样本PASS2/2，另1未知 C. UNKNOWN等于FAIL D. UNKNOWN等于PASS


### 6.7.10 单元测试、故障注入与回归

问题：怎样证明计算和异常边界正确，而不是只跑一遍“正常答案”？入口是 `python -m unittest discover -v`。原test_agent/test_reliability/test_rag提供Day1—5边界，本次test_evaluation增加45项；最终121项通过、跳过0，日志保留在regression_final.log。

测试输入是可控fixture、MockTransport、内存Qdrant或挂起子进程；输出是assert对返回值、调用次数和状态的约束。它验证代码契约，不测真实DeepSeek准确率。

```python
    def test_duplicates_consume_positions_without_double_credit(self):
        result = retrieval_metrics(["a", "a", "b", "c"], ["a", "b", "c", "c"])
        self.assertEqual((result["hits"], result["relevant"], result["returned"]), (2, 3, 3))
        self.assertAlmostEqual(result["ndcg"], 1.5 / (1 + 1 / math.log2(3) + .5))
```

```python
    def test_reference_only_quote_cannot_pass_actual_evidence_check(self):
        self.value["claims"][0]["quotes"][0]["quote"] = "Only present in ground truth"
        with self.assertRaises(ValueError): self.validate()
```

```python
    def test_independent_attempt_budget_prevents_extra_api_work(self):
        from evaluation.agent_eval import EvaluationTrace
        from test_agent import PLAN, agent
        from state import ResearchState
        with tempfile.TemporaryDirectory() as tmp:
            trace = EvaluationTrace(Path(tmp) / "e.jsonl", "local_001", max_model_attempts=1)
            with patch("budget.chat", return_value=PLAN) as chat:
                with trace.instrument(): final = agent.run_agent(ResearchState("fixture"))
        self.assertEqual(chat.call_count, 1)
        self.assertEqual(trace.model_count, 1)
        self.assertEqual(final.status, "limited")
```

```python
    def test_hung_cpu_worker_is_terminated(self):
        retriever=Retriever(Settings(tool_timeout=0.2),worker_target=hanging_worker)
        started=time.monotonic()
        try:
            with self.assertRaises(RagError) as cm:retriever.retrieve('预约')
            self.assertEqual(cm.exception.code,'retrieval_timeout')
            self.assertIsNone(retriever._process)
            self.assertLess(time.monotonic()-started,2)
        finally:retriever.close()
```

重复Chunk用例验证“不重复计分、仍占物理位置”；少于K、无GT、空结果分别验证分母和状态。BM25用真实Jieba/RankBM25实现测词法边界，但小fixture不拿来宣称真实中文召回。真实20题加载校验能防错误标签引用不存在ID。

Judge测试重点是不能借Ground Truth原文冒充actual_evidence，不能改写报告后称逐字摘录，不能借另一句的S编号。坏JSON两次后UNKNOWN，402不重试且usage未知。Trace测试用受控模型序列验证一次重试、一次工具缓存、输入State不变；独立预算耗尽时不得再调用API。消融测试同时验证Schema移除和执行器阻断，防止“只藏了按钮但接口仍可调用”。

原有故障注入复跑包括HTTP429/503、401/402/403、模型/任务超时、未知工具、非法JSON/参数、空Fetch、URL资格、去重、预算预留、停滞、非法引用和不可信网页指令；RAG覆盖连接失败、模型/维度错误、Worker超时回收和失败保留证据。挂起Worker测试真实spawn进程，再由200ms期限终止，不只是Mock一个超时异常。

`with patch(...)`结束恢复名称；Mock.side_effect可逐次抛异常/返回对象；assert_not_called适合验证“错误之后没有额外外部动作”。Java背景可类比JUnit/Mockito，但要注意Python patch的是调用处查找的名字，而不是总去patch原定义模块。

初始76、BM25阶段22、Judge阶段35、优化后117、最终121，是不同阶段的实际执行数。不能把这些相加当“总测试项”，因为原测试重复跑过；也不能把5次真实端到端执行计入unit test pass。最终121=20+26+30+45，新增44来源于evaluation测试。

#### 专项选择题


1. 121项离线测试全通过能否证明线上任务成功率100%？ A. 能 B. 不能，只说明被覆盖代码契约通过 C. 等于人工评审 D. 等于价格准确

2. Worker超时测试为什么使用真实子进程？ A. 测生产吞吐 B. 验证底层挂起工作确实被终止 C. 代替Ground Truth D. 增加Token

3. 想验证402后不再重试，应重点断言什么？ A. 最终文本很长 B. 外部调用次数只有1且状态正确 C. 随机睡眠 D. 分数提高

4. 不同阶段76、117、121三次测试应怎样汇报？ A. 合计313项独立测试 B. 分别报告阶段结果，最终121项 C. 只留最高分删旧日志 D. 所有都当真实API任务


### 6.7.11 RRF优化、RAG消融与Top-K敏感性

问题：定位局限后，如何做小范围、可解释、可回归的改进与对照？`fusion.reciprocal_rank_fusion()`是独立检索实验；`EvaluationTrace.instrument(...,without_local_rag=True)`实现临时消融；retrieval运行器对多个K分别真实调用。

RRF输入多路排好序的命中列表，输出保持原文的Top-K融合结果。每路同一Chunk只记一次，融合得分Σ1/(60+rank)，使用排名而不是原始分数。

```python
def reciprocal_rank_fusion(rankings, *, top_k=3, constant=60):
    if type(top_k) is not int or top_k < 1 or constant <= 0:
        raise ValueError("Invalid RRF parameters")
    scores, originals = {}, {}
    for ranking in rankings:
        seen = set()
        for rank, hit in enumerate(ranking, 1):
            cid = hit["chunk_id"]
            if cid in seen:
                continue
            seen.add(cid)
            scores[cid] = scores.get(cid, 0.) + 1 / (constant + rank)
            originals.setdefault(cid, hit)
    ordered = sorted(scores, key=lambda cid: (-scores[cid], cid))[:top_k]
    return [{**originals[cid], "rank": rank, "score": scores[cid], "score_type": "rrf"}
            for rank, cid in enumerate(ordered, 1)]
```

BM25漏local_010而向量能召回，向量漏local_008而BM25能召回，为组合提供了实际依据。两路各取Top-10，RRF c=60后取Top-3；没有为任何case写规则，也没有LLM改写。实测12/12命中、Recall40.08%、Precision66.67%、MRR0.875，平均热查询26.335ms。相对原向量Recall32.48%提升7.60个百分点，耗时增加5.148ms；新增BM25查询和更大的候选返回，生成Token增加0。

这些是同一已见12题上的开发集复测。RRF还没有进入默认Agent，不能把检索改善直接写成完整Agent任务成功提升。代码同分继续按Chunk ID排，重复候选不能靠重复出现在同一路多拿分。Java里可用Map累加，再按Comparator排序，很容易解释和手算。

E6用原Prompt的local_007完整Agent作对照，只移除并禁止本地工具；搜索和Fetch、模型、问题和主要Prompt/预算保持。无RAG真实运行Search3/Fetch2/local0，报告谨慎说明只能拿到其他产品公开文档，无法确认ResQ；Judge要点0/3、overall FAIL、false_refusal=true。这里false_refusal是按“固定库原本可答”的整体任务口径；在没有本地证据的消融环境中，拒绝编造反而是忠实的行为，不能因此指责模型应该靠猜。n=1只展示依赖关系。

E7对每个K=1/3/5/10实际查询12题，不是切一份Top-10后虚构四组耗时。K=10两方Hit均12/12，BM25 Recall61.41%、Precision31.67%，向量Recall65.40%、Precision32.50%。召回提高同时带来噪声和可能的上下文成本；本轮没有每个K都跑完整Agent，不能把潜在成本说成已发生费用。时间不单调，50个Chunk下微小差异受缓存和顺序影响。

Top-K=3是Day5默认的预算起点，不是证明过的最优参数。若做下一轮，应先保留独立题、再定候选数/阈值，避免看完同一12题后反复调到漂亮分数。

#### 专项选择题


1. 为什么RRF使用排名而不直接相加BM25与Cosine？ A. 原始分数尺度不同 B. 排名不需要数据 C. Cosine是概率 D. BM25必须大于1

2. RRF候选从每路3变10后，应报告什么代价？ A. 没有任何代价 B. 更多候选处理/返回和一次BM25查询的工作量 C. 必然多10倍LLM Token D. 自动降低费用

3. 关闭RAG后仍completed，但要点0/3，应怎样理解？ A. 任务成功 B. 程序正常完成，任务预期没满足 C. 应删掉消融结果 D. Ground Truth为空

4. 用同一12题选择和验证优化，能否宣称独立泛化？ A. 可以 B. 不可以，属于开发集复测 C. 只要Hit100%就可以 D. 只要用了RRF就可以


### 源码专项选择题答案

先独立完成各节题目，再对照原因。


**6.7.1**

1. B：独立检索入口跳过生成链路。

2. B：标签只能用于后验评分。

3. B：区分唯一题目数和执行次数。

4. B：它与Java的filter/collect用途相近。


**6.7.2**

1. B：相同数量仍可能内容不同。

2. B：比较检索必须使用稳定Chunk ID。

3. C：同维度不是兼容保证。

4. B：标注方法必须如实表达。


**6.7.3**

1. A：技术标识符是独立词法信号。

2. B：不得伪造有匹配的结果。

3. B：分数正负和是否匹配不等价。

4. B：这是确定性次序，不是额外相关性判断。


**6.7.4**

1. B：重复ID不能重复计数，也不填补物理槽位。

2. B：固定K口径保持可比较性。

3. C：没有相关集合就没有正常Recall分母。

4. A：MRR包含首相关位置的信息。


**6.7.5**

1. A：主实验只隔离检索器。

2. B：它不使用评测答案。

3. B：字段命名已明确包括前置检查。

4. B：执行失败不能被静默丢弃。


**6.7.6**

1. A：参考信息不得提前泄漏。

2. B：两个真实请求都可能消耗资源。

3. B：异常也是实验事实。

4. B：完成状态不等于任务质量。


**6.7.7**

1. B：实际证据与参考必须分开。

2. B：失败属于评审器，不直接归罪被评Agent。

3. B：结构保证不等于语义保证。

4. B：原报告的行为需另行核查。


**6.7.8**

1. B：客户端未知消耗不等于免费。

2. B：阶段统计要先说明包含关系。

3. B：缓存发生在不同层次。

4. B：样本规模不足。


**6.7.9**

1. B：历史失败也是证据。

2. B：可复现性要求版本边界。

3. B：不要把原子替换夸大成完整事务系统。

4. B：同时交代分母和覆盖。


**6.7.10**

1. B：单元与真实行为是不同证据层。

2. B：终止能力必须落到工作进程。

3. B：次数和错误路由是关键契约。

4. B：重复运行不等于新增测试。


**6.7.11**

1. A：融合避免分数尺度混用。

2. B：生成Token可不变，检索工作仍增加。

3. B：执行成功和任务成功必须分开。

4. B：需要未参与调参的独立样本。



## 6.8 真实实验结果学习

### 6.8.1 先读分子/分母，再看平均值

下表每格是该题命中的不同相关Chunk数/该题参考Chunk数，K一律为3。零是本次真的没召回相关证据，不是没有资料。RRF是后加的开发集实验，不能悄悄替换E1主结果。

|case_id|风格|参考数量|BM25|向量|RRF|
|---|---|---|---|---|---|
|local_001|technical|7|2/7|2/7|3/7|
|local_002|technical|7|2/7|1/7|2/7|
|local_003|technical|2|2/2|1/2|1/2|
|local_004|technical|5|3/5|1/5|2/5|
|local_005|technical|7|2/7|2/7|3/7|
|local_006|technical|4|1/4|2/4|2/4|
|local_007|colloquial|6|2/6|2/6|2/6|
|local_008|colloquial|5|1/5|0/5|1/5|
|local_009|colloquial|6|2/6|3/6|2/6|
|local_010|colloquial|5|0/5|2/5|2/5|
|local_011|colloquial|4|1/4|1/4|2/4|
|local_012|colloquial|4|2/4|2/4|2/4|


先找两处0：BM25的local_010、向量的local_008。再找同题参考数不同的影响：local_003只有2个参考，BM25能全部覆盖；local_001有7个参考，K=3即使全相关也不可能Recall达到1。你的口述必须交代参考集合包含多份部分支持/可替代证据，不能把Recall32.48%解读为“67.52%的事实都错了”。

Precision固定除以3；把上表BM25的hits求和是20，分母12×3=36；向量hits求和19，分母同为36。Recall则是每行先h/R再平均，参考数不同使它不等于总hits/总参考数。MRR关注第一个相关结果，所以向量MRR0.875高于BM250.8194，与BM25整体Recall较高并不矛盾。

### 6.8.2 为什么各有一题完全漏掉

local_010的问法是“把时段占住、写预约失败、会不会一直占着”。参考含条件抢占与同事务回滚，但BM25 Top-3首先返回综合状态流转、确认Service和分布式锁职责，文字共有信号压过了精确机制。`bm25_k3_local_010.json`保留了分数和全文；可以直接对照其expected_evidence查出缺少事务解释Chunk。

local_008把requestId说成“同一个请求号”，问“连点两次、换人或时段”。向量Top-3却是confirm Service和两段Mapper，属于预约领域但没有创建请求幂等的参考片段。仅凭相似度0.649左右不能认定相关；Ground Truth和实际原文才决定。源码中既有requestId查询和唯一约束，问题不是库里没有答案。

两方案的错误互补，因此有依据尝试通用RRF；没有依据针对这两题写关键词替换表。所有失败和标签都在优化前保存，之后未改题。

### 6.8.3 检索分数如何影响最终报告

原始Query一次Top-3与Agent多轮RAG不同。local_007的完整Agent实际做了三次本地检索，工具参数原样如下：

```json
[
  {
    "tool": "retrieve_local",
    "arguments": {
      "query": "ResQ 待确认预约超时 资源状态释放 候补处理"
    }
  },
  {
    "tool": "retrieve_local",
    "arguments": {
      "query": "待确认预约 超时阈值 资源锁定 候补转正 优先级"
    }
  },
  {
    "tool": "retrieve_local",
    "arguments": {
      "query": "候补队列 ZSet 排名规则 时隙释放 通知 资源状态 AVAILABLE RESERVED"
    }
  }
]
```

最终State有7条不同Evidence，包括超时转换、候补缺口与完整抢占SQL。一次原始Query的Chunk Recall不高，不代表多轮最后仍拿不到关键要点；重复Chunk也不会重复分配来源ID。反过来，关键证据已在State里也不保证Reporter正确重述它，下面就是本次真实错误。

### 6.8.4 引用全合法为什么仍会错

原报告中的这一行来自真正输出：

```text
| 资源模型 | 按 `resource_slot` 行级状态抢占（`status='RESERVED'` 且 `slot_end > NOW(3)`），非总库存计数 | [S6] |
```

同一次实际S6原文为：

```text
ResQ 按时隙状态抢占资源，不是一个总库存数字。reserveSlotIfAvailable 执行 UPDATE resource_slot SET status='RESERVED' WHERE id=slotId AND status='AVAILABLE' AND slot_end > NOW(3)。影响行数必须等于 1，否则预约冲突。
```

报告的status='RESERVED'被写成“抢占条件”；原文WHERE是AVAILABLE，SET目标才是RESERVED。引用ID存在，全文证据也存在，但断言与原文矛盾。这能同时解释Citation Validity高、Faithfulness有错、Correctness有错。需要引用的断言就算写了[S6]，Citation Support也不能记成功。

Judge抽的另外三句话有支持，给了PASS。Codex另选四句才发现表格错误，所以Judge3/3和额外样本3/4都要保留，不能相互覆盖。两者都是模型辅助核验，尚无人类独立确认；未枚举的其余重要断言数未知。mixed_001对公开COMMIT/ROLLBACK参考范围的覆盖也需要人裁定，不能只看Judge宽松的COVERED。

### 6.8.5 SQL错误完整定位：按数据流逐步排查

1. **语料**：原子抢占章节包含正确SQL，资料不缺。
2. **切块**：整条WHERE/SET在同一Chunk20里，不是边界被切断。
3. **Embedding**：实际查询正常返回、指纹一致，没有NaN/维度或Worker错误。
4. **Planner**：研究计划涵盖超时资源与候补问题，没有完全遗漏主问题。
5. **工具选择**：三次retrieve_local正常执行，未依赖通用网页推断私有规则。
6. **Query**：多轮改写找到了目标章节；原始Query对照实验另行保留。
7. **召回**：S6就是正确抢占SQL，不需要凭空再造证据。
8. **Evidence入State**：JSON的evidence与tool_events均可找到同一chunk_id和完整正文。
9. **Reporter输入**：generate_report序列化了state.evidence，不只传标题或摘要。
10. **重述阶段**：表格把SET结果状态当作WHERE前置状态，错误在生成解释。
11. **预算/异常**：5次模型、3次工具，未耗尽预算，无工具/模型重试或超时退出。
12. **标签**：本地SQL直接支持AVAILABLE前置，错误不是因为Ground Truth臆造了条件。

定位过程不需要“模型能力不行”这种笼统结论；每个环节都能指到文件和真实记录。优化前报告保留；修正Prompt只要求区分WHERE与SET，未把本题答案硬塞进业务。

### 6.8.6 优化后改善了什么，代价是什么

RRF从两路Top-10融合取3，Hit由原方案11/12到12/12，Recall由向量32.48%到40.08%、Precision由52.78%到66.67%，MRR仍0.875。实际平均热延迟从21.187ms到26.335ms；候选处理更多，还需一次BM25查询，LLM调用增加0。看上表逐题列而不是只看均值，任何单题退步也保留。

Reporter修正后的同题真实SQL表述为：

```text
- 抢占时隙的原子条件：`UPDATE resource_slot SET status='RESERVED' WHERE id=slotId AND status='AVAILABLE' AND slot_end > NOW(3)`，影响行数须为 1，否则视为冲突[S3]。
```

这个错误本次没有复现；要点写出了RESERVED→AVAILABLE。Total Token从14,504到14,079，耗时由15.955到13.914秒，确切原值见下表；不能把这一差值全部归功于Prompt优化，因为Planner查询、证据组合、API缓存与网络也变化。一次随机生成的前后对照不等于严格因果证明，更不等于消除所有SQL幻觉。

两个优化都用已见开发题；未做独立泛化验证。保留参数和失败本身，比反复改题直到100%更有工程意义。

### 6.8.7 Token与时间主要花在哪里

|运行|模型尝试|工具local/search/fetch|Input|Output|Total|端到端/s|
|---|---|---|---|---|---|---|
|核心本地|5|3/0/0|11970|2534|14504|15.955|
|核心混合|5|2/1/1|13769|2944|16713|31.883|
|核心缺资料|5|3/1/0|12433|2284|14717|16.531|
|SQL提示复测|5|3/0/0|12038|2041|14079|13.914|
|无RAG消融|7|0/3/2|27899|2517|30416|22.111|


核心三题Input38,172、Output7,762，大头是多轮携带计划、历史工具消息和证据的输入；Reporter还要读全文证据并生成报告。混合题Fetch单独13.845秒，是比本地热检索更明显的等待。Embedding是CPU本地工作，不计DeepSeek Token，首次Worker启动与模型加载另算。

Judge核心6次总49,457 Token，比核心Agent45,934更多；标签、证据与报告同时进入评审输入，逐字摘录失败又带来重试。评测不应无限重试以追求一个“可用分数”。全部批次共37次模型尝试，有10次属于Judge。费用未知，Token缓存字段可以记录，但没有真实费率就不输出虚构人民币。

阶段累计时间有包含关系，Reporter时间已经含自己的模型请求；图工作时间不能简单把所有列相加。核心3题不足以估计稳定P95/P99，没有做生产负载测试。

### 6.8.8 消融与参数实验怎样读

原Prompt下完整Agent有本地私有证据；关闭RAG后只得到Hospitable和apaleo其他产品公开文档。两版都completed，无RAG却要点0/3、任务FAIL，说明你测的是“完成用户目标”，不是“正常返回Markdown”。无RAG不编造ResQ事实是证据诚实性上的优点，但仍没有回答原问题；不要混淆这两个维度。

以下K实验每行都是实际执行12次，不是重用一次排序伪造耗时：

|方案|K|Hit|Recall|Precision|MRR|真实平均查询/ms|
|---|---|---|---|---|---|---|
|bm25|1|75.00%|16.35%|75.00%|0.7500|0.400|
|bm25|3|91.67%|36.03%|55.56%|0.8194|0.344|
|bm25|5|100.00%|45.79%|45.00%|0.8403|0.271|
|bm25|10|100.00%|61.41%|31.67%|0.8403|0.264|
|vector|1|83.33%|18.71%|83.33%|0.8333|19.659|
|vector|3|91.67%|32.48%|52.78%|0.8750|20.298|
|vector|5|91.67%|39.52%|40.00%|0.8750|20.641|
|vector|10|100.00%|65.40%|32.50%|0.8869|20.626|


K增大后Recall提高、Precision降低，是更多相关证据和更多噪声共同进入上下文的结果。默认K=3控制上下文起点，K=10检索更全却不能直接证明报告更好；本轮没为每个K都跑Agent，也没有实际测这些潜在输入的生成费用。查询顺序固定、样本小，时间不单调不能解释为“更大K更快”的稳定规律。

### 6.8.9 本轮可支持与不能支持的结论

可以支持：在固定50-Chunk、12本地题、给定分词/模型/参数下的真实排序指标；三类真实任务的工具与用量记录；一个已证实生成语义错误；RRF的同题开发集改善；一次关闭私有知识后的任务失败；121项代码契约回归通过。

不能支持：向量普遍不如BM25、RRF生产准确率100%、消除幻觉、独立泛化提升、稳定生产P99或真实人民币成本下降。20题标签与所有语义评审仍待人核验；核心只真实执行3个唯一问题，另2次是同题优化/消融，不能写成5道不同题全部成功。

## 6.9 项目面试专项：20题与参考回答

### 1. 为什么给这个Agent做Eval？

completed只能证明流程和引用格式过关。本轮引用ID全部合法，仍发现SQL前置状态错误；所以我把检索命中、任务完成、断言支持和运行成本拆开，保存原始排名、State和报告，能沿数据流定位问题。

### 2. BM25与向量检索有什么区别？

BM25用Jieba和技术标识符统一分词，按词频、稀有程度和长度归一化评分；向量用中文BGE把Query和原文编码后在Qdrant按Cosine检索。同一50个Chunk/12题Top-3，两方都11/12命中，但Recall和MRR不同，没有先假定向量更好。

### 3. 为什么选择BM25作为基线？

它独立、便宜、可解释且不需要LLM，能检查向量方案到底增加了什么。索引只构建一次，英文标识符完整casefold、中文统一Jieba分词；空查询、空语料、无词法交集和稳定同分排序都有边界测试。

### 4. Ground Truth怎么构建？

从8篇真实文档与ResQ固定提交4384437核对20题，标注稳定Chunk ID、路径/章节、关键要点和行为预期；混合题列公开依据，缺资料题明确缺什么并核对源码范围。由Codex辅助对照、human_verified=false，尚不能冒充人工金标准。标签在首次实验前冻结。

### 5. Recall@K和Precision@K怎么计算？

对前K个物理位置命中的不同相关Chunk记h，Recall=h/参考不同Chunk数，Precision=h/K；不足K也固定除K。真实local_003有2个参考、BM25命中2，因此Recall2/2、Precision2/3。空GT排除，重复ID不重复得分，运行失败另计。

### 6. 如何保证对照实验公平？

固定同一manifest、Chunk ID、原文、问题、GT、K和指标；Collection逐页核对全部50点与payload。主实验不用LLM重写。BM25词法无交集可拒返、向量无阈值通常返K条，预处理与拒返差异写清，分数不直接横比。

### 7. 怎么判断引用真的支持断言？

先查ID，再把报告事实拆开，核对对应实际原文的条件、范围和时序。程序校验逐字摘录，模型辅助语义评审区分SUPPORTED/CONTRADICTED/INSUFFICIENT/UNKNOWN；本轮S6存在但报告把WHERE AVAILABLE写成RESERVED，就是编号有效仍不支持。

### 8. 为什么LLM-as-a-Judge不完全可靠？

生成与Judge同用deepseek-flash，可能有共同错误、自我偏好和抽样偏差。核心Judge两份PASS仍漏过SQL错误；全部5份评审的10次请求中6次没通过逐字校验。结构校验能防伪摘录，不能自动证明语义，关键结论仍要人复核。

### 9. Judge自身失败怎么处理？

每份最多2次、独立120秒和批次尝试预算；保存原response、usage和校验错误。核心配额题两次摘录失败后记UNKNOWN，不记Agent零分，也不改原报告。重新评审换run目录，不覆盖历史或无限重试。

### 10. 为什么程序执行成功率不等于任务成功率？

无RAG消融仍completed，但只取得其他产品网页，ResQ要点0/3、任务FAIL；核心信息不足题明确不给虚构每日配额，反而符合预期。execution_success、report_completed、任务评审与评审覆盖率分别保留。

### 11. 如何统计真实Token与费用？

读取每次API usage里的prompt/completion/total及cache hit/miss字段，包括返回了usage的格式失败；缺失字段保留unknown_requests。核心Agent45,934 Token，核心Judge49,457；全部37次分成Agent27、Judge10。未核实计费规则，费用为未知，不按字符伪估。

### 12. 你怎样进行失败归因？

先确认语料和Chunk，再查Embedding/Planner/Query/召回、Evidence入State、Reporter输入、生成解释和预算异常。SQL案例中正确SQL完整进入S6并传给Reporter，所以定位为生成重述错误；不能笼统说检索失败或模型不行。

### 13. 消融实验如何设计？

同一local_007、原Prompt、模型、公开搜索能力和预算，只去掉并禁止本地工具；没有永久修改业务RAG。完整版本与无RAG版本分别有真实轨迹，后者local0、Search3、Fetch2、要点0/3。n=1只展示私有知识依赖，不估计总体收益。

### 14. 为什么Top-K默认3？

沿用Day5控制上下文成本的起点，不是已证明最优。E7实际查询1/3/5/10，K10两方Hit12/12，Recall提高但Precision约三成。没对每个K运行完整Agent，也不能把潜在上下文算成已发生生成费用。

### 15. 当前样本规模有什么局限？

只有50 Chunk、12本地检索题、3个核心真实问题，标签有语义冗余且无人类独立核验。风格组各6题、消融仅1题，无独立测试集或显著性证明；P95/P99只是实现的经验插值，不能当生产SLA。

### 16. 评测发现了哪些真实问题？

BM25漏口语事务回滚题，向量漏重复点击的创建幂等题；原Reporter把SQL目标状态当WHERE前置；Judge摘录格式不稳且抽样漏检。它们发生在不同阶段，用排名、State和原文逐项定位。

### 17. 实际做了什么优化？

独立评测里加通用RRF c=60，两路各Top10融合取3，不加题目词表、不比较异尺度score；默认Agent尚未切换。Reporter补通用WHERE/SET区分规则并真实同题复测，没有把本题答案硬编码进Prompt。

### 18. 如何证明优化有效、又如何防止夸大？

保留优化前数据、固定语料标签和同题指标，RRF Hit11/12到12/12、Recall较原向量+7.60个百分点，实测平均+5.148ms且无生成调用。Reporter复测未复现SQL错误，但查询/证据和模型仍有随机性；这是开发集复测，尚无独立泛化或严格因果证明。

### 19. 以后如何扩展评测？

先人工核验标签并建立独立留出题，再多次运行随机生成、标注更完整断言和任务级规则；区分纯排序和拒返策略。Judge可用span索引减少逐字抄写失败，并保留人工仲裁；根据真实成本限制题数，再考虑把RRF接入Agent后的端到端回归。

### 20. 简历怎么准确表达成果？

写冻结8文档/50 Chunk与20题，在12道本地题比较BM25和Qdrant，完成3类真实任务、121项回归和独立Judge；RRF开发集12/12命中并标注范围。不要写生产准确率100%、完全消除幻觉、人工标注已完成或人民币成本下降。

## 复现与进一步阅读

最短学习闭环：先打开6.7.1和6.7.2，接着用6.7.4对照 `artifacts/day6/runs/retrieval_before/bm25_k3_local_003.json` 手算；再读6.7.6里的真实State、6.8.5的SQL定位。首次只运行BM25和离线测试，不需要生成API；真实Agent/Judge按自己的授权和预算显式执行。

完整命令、各run路径、所有分子/分母与待人工项见 [真实报告](Day6_Evaluation_Report.md)。要上传普通ChatGPT逐节学习，使用 [源码汇总](Day6_Source_Code_Overview.md)，其中为实际源码和真实摘要，没有密钥或第三方库完整源码。完整原始报告、JSON和日志仍在项目内保留。

参考实现与公开原理：RankBM25官方仓库说明需自行统一预处理；Jieba采用固定已安装版本；Redis锁与MySQL事务的公开文档仅解释通用原理，不替代ResQ实际源码。[RankBM25](https://github.com/dorianbrown/rank_bm25)、[Jieba](https://github.com/fxsjy/jieba)、[Redis锁](https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/)、[MySQL事务](https://dev.mysql.com/doc/refman/8.4/en/commit.html)。
