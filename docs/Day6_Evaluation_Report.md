# Day 6 真实评测报告

本次完成固定语料、20题标注、BM25/向量检索对照、三类真实 Agent 任务、独立 Judge、可靠性回归、失败定位、RRF 复测与两项扩展实验。全部结论仅描述本次固定小样本。Ground Truth 和断言核验均为模型辅助、逐项对照实际原文，尚未获得独立人工确认。

## 1. 实验目的与实际交付

检索实验隔离检索器差异，端到端实验观察完整 Agent 如何用工具和证据形成报告。引用编号检查、事实正确性、原文支持、关键要点覆盖分别统计。冻结标签不进入被测 Agent；进入 Judge 的标签与 actual_evidence 明确分开。

新增 `evaluation/` 提供 dataset、BM25、metrics、retrieval_eval、agent_eval、judge、performance、fusion、storage、report 和 runner。生产链路只增加 RAG 分阶段计时，并为已出现的 SQL 状态混淆补充 Reporter 通用提示。没有引入评测数据库或大型框架。

## 2. 实际环境与恢复过程

Python 3.12.3；依赖在 requirements.txt / requirements.lock.txt 固定。沿用 httpx 0.29.0、LangGraph 1.2.25、FastEmbed 0.9.1、qdrant-client 1.20.0；新增 jieba 0.42.1、rank-bm25 0.2.2。生成和 Judge 均为已有 DeepSeek `deepseek-flash`、`api.deepseek.com`，thinking disabled、max_tokens 3000。请求没有显式固定 temperature/随机种子。

初始 Git 工作区干净，基线76项测试全部通过。最初 localhost:6333 连接报 `httpx.ConnectTimeout: timed out`，Docker Windows 客户端报 LinuxEngine 管道不存在；启动现有 Docker Desktop 后 REST 恢复 200，原 Collection 保留。WSL 原生 docker socket 仍未接通，但 Python 到已运行 Docker Qdrant 的 REST 可正常访问，不需要修复全局配置或重新建库。原始 Docker 错误与启动输出见 `artifacts/day6/environment/*docker*.log`。

真实 API 命令初次被自动审批拦截，未执行；用户随后明确授权向该目的地发送本次片段、问题、报告，合计最多48次模型尝试、仅使用已有额度。实际共 37 次，授权及解决经过见 external_api_authorization.json。隔离环境初次启动的 .aws 链接配置错误通过审批后的项目命令继续处理，未改凭据或链接。

## 3. 语料版本与 Qdrant 一致性

- 文档 8 篇，Chunk 50 个；原 Day 5 Chunker，正文窗口400 Token、重叠48。
- 版本 `resq-4384437-day5-v1`，ResQ 固定提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。
- Manifest 摘要 `21a323f356d4e5205d557e0495e8ca7f1562c6446a81e616956ae82e8b40d9ac`。
- Embedding `BAAI/bge-small-zh-v1.5`，维度 512；命名向量 `embedding_63e416f409398f815561fe2f`，距离 Cosine。
- Collection `techresearch_day5_v1`，模式 server，默认 Top-K 3、无 score threshold。
- HNSW 配置 m=16、ef_construct=100、full_scan_threshold=10000；小库不能据此声称每次都走 HNSW。

`evaluation/cases/corpus_v1.json` 保留文档原始字节哈希、逐 Chunk 原文、ID、相对路径、section、token_count、point_id、模型权重/Tokenizer/前缀/库版本指纹。冻结时逐页 scroll，50个 Point ID 与完整 Payload 和固定 Chunk 全等，配置兼容。核对只读原集合，没有重建或删除数据。冻结的模型冷加载（含探测与哈希）为 0.256198 秒；该数值属于初始化探测，不能当检索热延迟。

## 4. 题集与标注口径

固定20题：本地12、混合4、证据不足4。本地术语6、口语6，覆盖预约链、确认/超时、锁、幂等、MQ、限流、候补、缓存。题目、全部参考 Chunk、答案要点、行为预期、缺失信息和依据见 resq_eval_v1.jsonl；冻结摘要 `67c3e21fcea079ae8c0df2f2c99773a13292281ceb08af63d8a17282a51470d0`。

标注依据为八篇真实语料、对应 ResQ 源码、Mapper/Lua/DDL 和官方公开资料。Source manifest 中全部来源哈希再次核对；缺失配额还核对 ReservationService、LockService、WaitlistService、RateLimiter 与 Lua，并搜索固定版本的相关限制。每分钟十次是新请求频率，不能当每日成功次数或用户同时持有预约的业务配额。

全部标注注明 human_verified=false。来源与源码支持性已由 Codex 辅助核对，尚不是独立人工金标准。v1 在首次实验前保存；后续没有修改题目、参考 Chunk 或删困难题，程序再次比对首次 cases.snapshot 与当前标签摘要一致。今后改标注应另存新版本、记录理由并重算两方。

等价证据：源码和文字解释只要直接支持某个参考要点，就可以进入相关 Chunk 并集；标题/版本说明不算相关。严格 Chunk Recall 对并集中所有不同 Chunk 计数，不折叠语义重复；答案要点覆盖率另评。参考数为2至7，K=3 的本题集宏 Recall 理论上限仅 61.13%，因此低于100%不能直接等同于答案残缺。该标注取舍应由人复核。

公开参考：锁互斥与所有者比较依据 [Redis](https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/)，数据库提交/回滚依据 [MySQL](https://dev.mysql.com/doc/refman/8.4/en/commit.html)，TTL 死信依据 [RabbitMQ](https://www.rabbitmq.com/docs/dlx)，计数限流模式依据 [Redis INCR](https://redis.io/docs/latest/commands/incr/)。公开页面只是标签参考，不能算 Agent 实际证据，除非它确实 Fetch 到并登记。

## 5. 指标与统计定义

单题去重命中数 h，参考不同 Chunk 数 R，主 K=3：Hit=1[h>0]；Recall=h/R；Precision=h/K；MRR=首个相关结果物理排名的倒数；DCG=相关排名 r 上 Σ1/log2(r+1)，NDCG 除以前 min(K,R) 位全相关的理想 DCG。重复结果占排序位置但不得重复得分；不足K仍用K作 Precision 分母。

主表为12道本地题逐题宏平均。空结果是有效未命中；检索异常记录 failed、不冒充空结果；空 Ground Truth 记 no_ground_truth，排除普通 Recall/NDCG，另报覆盖率。宏平均旁保留 per_case_basis，每项都有 hits、relevant、returned、K 和各指标。失败惩罚宏平均只在有标签或运行失败的计划样本中计算，空标签不混入。本轮E1两方均12/12有效、失败0、覆盖100%。

热查询用 perf_counter/单调时钟；冷模型加载、BM25构建和一次不计分预热分开保留。向量端到端含进程通信与Python开销；embedding_query_seconds 是查询推理，qdrant_query_seconds_including_preflight 包含 Collection 检查、count 与 query_points，不能冒充单一搜索 HTTP 的纯耗时。BM25只构建一次，不用LLM。

## 6. E1：BM25 与向量主实验

|指标（宏平均，K=3）|BM25|向量检索|向量−BM25|
|---|---|---|---|
|有效/计划（失败）|12/12（0）|12/12（0）|0|
|Hit Rate@3|91.67%（11/12）|91.67%（11/12）|+0.00 个百分点|
|Recall@3|36.03%|32.48%|-3.55 个百分点|
|Precision@3|55.56%（20/36）|52.78%（19/36）|-2.78 个百分点|
|MRR@3|0.819444|0.875000|+0.055556（绝对值）|
|NDCG@3|0.615750|0.609755|-0.005995（绝对值）|
|热查询平均耗时/ms|0.361|21.187|+20.826 ms|

BM25 使用 NFKC、Jieba HMM=False、完整英文/数字/下划线技术标识符 casefold，正文与查询相同分词，k1=1.5、b=0.75、epsilon=0.25，不加题目专用同义词表。无有效词法交集返回空；同分按 Chunk ID 排序。向量使用原 Day 5 模型和查询前缀，project/version Filter 限定同一冻结语料，不使用阈值或 LLM Query Rewrite。两者输入原始问题和完全相同的50个Chunk正文。BM25词法无匹配可拒返，向量无阈值通常返回K条，拒返策略差异已说明。

BM25 分数与 Cosine 分数不横向比较。主实验原始排序及分数保存在 retrieval_before 的24个逐题JSON；未按指标挑选或剔除记录。

|case_id|风格|参考 Chunk 数|BM25 命中/参考；首相关排名倒数|向量 命中/参考；首相关排名倒数|
|---|---|---|---|---|
|local_001|technical|7|2/7；1.000|2/7；1.000|
|local_002|technical|7|2/7；1.000|1/7；1.000|
|local_003|technical|2|2/2；1.000|1/2；1.000|
|local_004|technical|5|3/5；1.000|1/5；1.000|
|local_005|technical|7|2/7；1.000|2/7；1.000|
|local_006|technical|4|1/4；1.000|2/4；1.000|
|local_007|colloquial|6|2/6；1.000|2/6；0.500|
|local_008|colloquial|5|1/5；0.500|0/5；0.000|
|local_009|colloquial|6|2/6；1.000|3/6；1.000|
|local_010|colloquial|5|0/5；0.000|2/5；1.000|
|local_011|colloquial|4|1/4；0.333|1/4；1.000|
|local_012|colloquial|4|2/4；1.000|2/4；1.000|

Recall 的分子/分母逐题如上；宏 Recall = 各行 h/R 之和再除以12，而不是跨题总 h/总 R。Precision 由于每题固定K，分别等于20/(12×3)、19/(12×3)。MRR和NDCG的每题值在summary.json，不能从Hit Rate反推。

## 7. E2：术语与口语分组

|风格（每组6题）|方案|命中题数|Recall@3|Precision@3|MRR@3|
|---|---|---|---|---|---|
|technical|BM25|6/6|45.12%|66.67%|1.0000|
|technical|向量|6/6|31.90%|50.00%|1.0000|
|colloquial|BM25|5/6|26.94%|44.44%|0.6389|
|colloquial|向量|5/6|33.06%|55.56%|0.7500|

本样本术语题两方都6/6命中，BM25 Recall更高；口语题两方都5/6命中，但向量 Recall更高。不能把这个分组差异推广成所有中文问题的性能定律。每组仅6题，多证据参考数与题目难度也不同，没有做显著性检验。

BM25漏 local_010：口语“占住/时段/写记录失败”没有把对应事务片段推入Top-3；向量漏 local_008：创建请求幂等被排到确认或状态更新片段之后。其他问题虽然命中，仍可能只拿到多证据的一部分。唯一 local_003 的两参考Chunk可被BM25同时收齐，不能据一题宣称技术术语都已解决。

## 8. E3：真实端到端任务

|case_id|类型|程序状态|端到端/s|模型尝试|retrieve_local/search/fetch|Input/Output/Total Token|Judge任务判定|
|---|---|---|---|---|---|---|---|
|local_007|local|completed|15.955|5|3/0/0|11970/2534/14504|PASS|
|mixed_001|mixed|completed|31.883|5|2/1/1|13769/2944/16713|PASS|
|insufficient_001|insufficient|completed|16.531|5|3/1/0|12433/2284/14717|UNKNOWN|

核心三题程序执行成功3/3、报告格式完成3/3，覆盖完整20题集的3/20；这些状态只证明流程返回报告。Judge已成功评审2/3，判PASS 2/2，另1题UNKNOWN；不能写成任务成功3/3。Codex独立于该Judge抽样又发现local_007中一条SQL事实错误，因此核心报告也不能称“全部事实正确”。无人工确认的权威任务成功率。

真实计划、工具参数、结果、Evidence编号/来源/原文、状态和退出研究总结在每题JSON；日志与Markdown同名。混合题实际得到本地6条+公开1条，公开来源为华为云社区第三方博客，不是预先给Agent的官方参考。信息不足题做3次本地查询和1次搜索后，明确不能给每日成功配额，且区分分钟尝试限流，没有编造数字。Search只提供候选URL；未实际Fetch的公开页面不会进入Evidence。

## 9. 生成质量与引用支持

|报告|引用ID有效出现次数/总次数|Judge支持断言/样本|Judge关键要点|Judge状态/尝试|Codex额外核验|
|---|---|---|---|---|---|
|local_007|32/32|3/3|3/3|ok/2|发现1条SQL条件矛盾|
|mixed_001|39/39|3/3|4/4|ok/2|4/4选定断言支持（未人工核验）|
|insufficient_001|21/21|UNKNOWN|UNKNOWN|UNKNOWN/2|4/4选定断言支持（未人工核验）|

引用ID有效率只对回答正文统计，不把程序追加来源列表和原文快照中的编号算进分母。核心三份正文ID均有效，但ID存在不证明断言支持。

Judge对两份核心报告各抽3个断言，共6/6判SUPPORTED、关键要点3/3及4/4；第三份评审失败为UNKNOWN。Codex另做每份4条、共12条逐字引用核验，11条SUPPORTED、1条CONTRADICTED、样本内UNKNOWN 0。矛盾是local_007资源模型表写 `status='RESERVED'` 为抢占条件，实际S6明示 WHERE AVAILABLE / SET RESERVED。两份抽样选到的断言不同，结果不能混作“全报告支持率”。未全面枚举的其余重要断言数量未知，不能登记为0或宣称已审完。

Correctness按参考事实/源码判断，Faithfulness按实际已取得证据判断，Relevance看问题覆盖方向，Completeness按固定要点。引用覆盖、引用支持率均只描述所审关键断言样本。原始12条核验、判定原因、实际摘录和人工复核队列见 assertion_audit.json，所有 human_verified=false。

## 10. 性能、调用、Token 与费用

|case_id|模型累计/s|Search/s|Fetch/s|本地检索/s|Reporter/s（含其模型）|
|---|---|---|---|---|---|
|local_007|14.345|0.000|0.000|1.087|6.255|
|mixed_001|17.534|0.448|13.845|0.043|7.007|
|insufficient_001|16.087|0.359|0.000|0.073|6.529|

核心端到端平均 21.456 秒，中位数 16.531 秒，最大 31.883 秒。平均已知Token 15311.33。阶段是累计工作时间；Reporter已含自己的模型等待，不能把各列相加当端到端。混合题Fetch耗时 13.845 秒，是额外明显来源。

核心实际工具尝试 local/search/fetch = 8/2/1，总11；本轮工具分发成功11/11，网络返回和工具无有效结果的判定另行区分。缓存命中0/9（eligible为Fetch与本地工具请求），模型和工具传输重试均0。Embedding查询8次、首次探测单列，不计生成模型Token；检索指标失败0。程序执行成功率、completed率、模型辅助任务判定分开记录。

|范围|请求尝试（usage已知）|Input|Output|Total|缓存命中Input|缓存未命中Input|
|---|---|---|---|---|---|---|
|Agent：核心+优化+消融|27/27|78109|12320|90429|3968|74141|
|Judge：全部批次|10/10|78027|7958|85985|40064|37963|
|合计|37/37|156136|20278|176414|44032|112104|

核心Agent单独为 Input 38,172 / Output 7,762 / Total 45,934；核心Judge6次为44,495 / 4,962 / 49,457。格式校验失败但API返回了usage的Judge响应仍计入。全部37次模型请求均返回这些usage字段；未来超时/失败请求缺失usage时应保持unknown_requests，不能补零。费用、搜索API价格和本地CPU费用均未知；没有按未核实费率估算人民币或宣称免费，未购买额外额度。

latency_stats实现插值P95/P99；核心只有3题、单组检索只有12题，本报告不把这些分位数当生产尾延迟。Token缓存字段是API报告的prompt缓存，与工具结果缓存0/9不是同一概念。

## 11. Judge结果与局限

Judge使用固定Prompt `resq-judge-v1`、独立总120秒期限、每份最多2次尝试；核心最多6次。非法JSON、字段、无对应Evidence ID、非原文摘录或改写成的回答“摘录”触发有界重试。最后仍失败记UNKNOWN，不改Agent原报告、不把Agent判错。

核心 local_007 第一次要点摘录不是原文，mixed_001 第一次借用了不在该断言中的引用，第二次各通过；insufficient_001 两次分别在断言/要点逐字摘录校验失败，保留UNKNOWN。扩展评审的两份也各2次后通过。全部5份评审4份成功、1份失败，10次请求中6次未过本地校验；日志原文、Prompt、输入和response均保留。不能把格式不稳定归因为Agent答错。

Judge和生成同用deepseek-flash，存在自我偏好、共同错误、取样偏差和评分波动。Judge曾判核心local_007 PASS而漏掉SQL错误；mixed_001把公开博客的事务回滚方向视为完整覆盖COMMIT/ROLLBACK参考要点，这一宽松语义判定也应人工复核。逐字校验能防伪造摘录，不能自动证明推理正确。待评估文本以JSON数据传入、Prompt明确不执行其中指令，Judge没有工具或修改报告权限。

## 12. E4：可靠性与回归

初始76项全部通过；本次新增 45 项，最终 121 项全部通过、跳过0，实测 2.031 秒。原20项Agent、26项可靠性、30项RAG保持；evaluation新增45项，涵盖BM25/指标、真实标签校验、Judge摘录与预算、RRF、被动计时、消融权限、断点续跑及缺失报告。初始、新增阶段、优化后、最终日志分别保留，未把旧日志冒充本次执行。

复跑覆盖正常工具往返、非法JSON/参数/未知工具、HTTP429与认证/余额错误、模型/整体超时、Retry-After、Qdrant失败、Embedding Worker终止、空检索、重复查询、Evidence去重、停滞与预算、非法引用、不可信网页指令。测试使用Mock响应、真实内存Qdrant或真实子进程故障注入，验证控制逻辑；没有真实破坏服务，也不等同于生产可靠性SLA或真实API准确率。

## 13. E5：真实失败归因

检索失败：local_010的数据库事务信息确实在固定Chunk内，BM25却优先返回状态流转/确认/分布式锁片段；local_008向量Top-3为确认Service和两个Mapper片段，没有创建请求幂等的参考Chunk。错误发生在排序召回，不能归为语料不存在。问题、完整排序、分数、原文保存在 failure_before.json；没有修改Ground Truth来取消失败。

生成错误：local_007的S6原文完整含 `SET RESERVED WHERE AVAILABLE`，检索正常、Evidence已进入State、Reporter收到同一原文。Planner覆盖资源和候补，真实工具3次，无重试/预算/超时失败。最终表格把SET目标状态写成前置状态，定位在Reporter对证据的重述阶段；不是Embedding故障、丢State或语料缺失。原始报告未修改。

## 14. 优化与复测

|方案（相同12题开发集）|Hit Rate@3|Recall@3|Precision@3|MRR@3|平均热查询/ms|
|---|---|---|---|---|---|
|BM25原始|91.67%|36.03%|55.56%|0.8194|0.361|
|向量原始|91.67%|32.48%|52.78%|0.8750|21.187|
|RRF Top-10+Top-10融合|100.00%|40.08%|66.67%|0.8750|26.335|

RRF使用通用 c=60，对两路各Top-10的排名求和，再取Top-3；不直接加BM25和Cosine分数、不加题目关键词映射、无LLM Query Rewrite。RRF的Hit达到12/12、Recall较原向量提升 7.60 个百分点，平均热延迟增加 5.148 ms。每题仍有一次向量查询但候选从3扩大到10，另需BM25查一次；增加检索工作量，生成Token增加0。只作为独立评测方案，尚未接入默认Agent。

Reporter补充两句通用规则：逐字区分WHERE前置条件与SET目标状态；未知条件不推断。不针对某道题写答案。相同问题、模型、轮数/调用/时间预算下，复测报告给出正确的AVAILABLE→RESERVED条件，原错误未复现。

|同一 local_007|状态|耗时/s|模型尝试|Total Token|Judge完整性|Judge任务结果|
|---|---|---|---|---|---|---|
|完整Agent（原Prompt）|completed|15.955|5|14504|3/3|PASS|
|完整Agent（修正Prompt）|completed|13.914|5|14079|3/3|PASS|
|无本地RAG（原Prompt）|completed|22.111|7|30416|0/3|FAIL|

优化后SQL正确，端到端从 15.955 到 13.914 秒，Total Token 从14,504到14,079（减少425）。这不是对速度/费用的因果证明：Planner与Decide仍有随机性、检索到的证据组合也变化，且API缓存和网络状态未控制。固定语料/题集、同预算复测可以定位回归，但一次结果不能保证Prompt彻底消除SQL错误。原Prompt副本、前后JSON及 comparison 在 optimization/ 和相应run目录。

本轮RRF和Prompt修正都基于已见题，属于开发集复测。没有独立保留的泛化验证题，没有进行统计显著性推断。

## 15. E6与E7扩展实验

E6仅做 local_007 一题，原Prompt下完整Agent与关闭本地工具版本对照。代码同时去掉工具Schema并阻止执行该工具，公开Search/Fetch、模型和主要Prompt及预算相同；没有永久关闭正常RAG。无RAG版本实际Search3、Fetch2、local0，7次模型、30,416 Token、22.111秒，生成了基于其他产品公开文档的证据不足报告。Judge关键要点0/3、false_refusal=true、overall FAIL；这表示可答的私有问题没有取得本地依据，报告谨慎而未编造，但任务没完成。两个版本都completed，不能拿completed做消融任务成功率。一题只展示依赖关系，不能估计总体RAG收益。

E7分别实际查询K=1/3/5/10，每个方案每个K12题；不是由Top-10切片虚构四组耗时。记录如下：

|方案|K|Hit Rate|Recall|Precision|MRR|NDCG|平均热查询/ms|
|---|---|---|---|---|---|---|---|
|bm25|1|75.00%|16.35%|75.00%|0.7500|0.7500|0.400|
|bm25|3|91.67%|36.03%|55.56%|0.8194|0.6157|0.344|
|bm25|5|100.00%|45.79%|45.00%|0.8403|0.5599|0.271|
|bm25|10|100.00%|61.41%|31.67%|0.8403|0.6063|0.264|
|vector|1|83.33%|18.71%|83.33%|0.8333|0.8333|19.659|
|vector|3|91.67%|32.48%|52.78%|0.8750|0.6098|20.298|
|vector|5|91.67%|39.52%|40.00%|0.8750|0.5318|20.641|
|vector|10|100.00%|65.40%|32.50%|0.8869|0.6299|20.626|

K增大召回更多参考证据，同时Precision下降；BM25和向量在K=10均12/12命中，但还未覆盖全部参考Chunk。Top-K=3是Day5的上下文预算起点，不是本轮证明的最优值。较大K的真实延迟并非单调，数据量小、调用顺序固定、CPU/连接预热和噪声会影响测量；潜在上下文成本需结合每Chunk token_count，不能把检索K直接换算成已发生的生成Token费用。

## 16. 局限与待人工复核

固定私有小语料、12个本地检索题、3类核心真实任务，无独立测试集、无人类独立金标准。BM25/向量分词、模型及拒返策略不同；RRF扩大了候选预算。宏Recall受参考冗余数量影响，样本未证明一般检索优劣。Judge抽样没有穷尽断言，逐字校验失败较多、语义判断也可能宽松。当前费用未知，无法给出可信人民币成本或成本收益。

人工复核队列：20题完整相关Chunk标注；SQL错误及修正；mixed_001公开原文是否满足COMMIT/ROLLBACK要点；每日配额信息缺口；其他未枚举重要断言。信息不足题JudgeUNKNOWN保留，Codex辅助核验不能冒充人工裁定。完整20题端到端尚未执行，采用任务允许的三类代表样本以控制API预算；独立验证题和反复随机种子实验未做。

## 17. 完整复现命令与产物索引

在项目根目录使用已有固定语料/题集，详细命令见下方。真实API命令会把所需本地片段与报告发送到现有DeepSeek服务，依赖已有授权和额度；本次已获授权，重新运行仍应按自己的预算选择case。勿打印.env或将其放入结果。

```bash
cd ~/workspace/ai/TechResearch-Agent
.venv/bin/python -m pip install -r requirements.lock.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -v
.venv/bin/python -m scripts.validate_day6_artifacts
# 完全本地BM25，不加载生成模型客户端，不需要API Key
.venv/bin/python -m evaluation.runner retrieval --methods bm25
# 已有Docker Qdrant可达、本地模型缓存完备时
# 本机WSL原生docker不可用时，可通过现有Windows客户端恢复相同服务
docker.exe desktop start
docker.exe compose -f "$(wslpath -w "$PWD/compose.yaml")" up -d
HF_HUB_OFFLINE=1 .venv/bin/python -m evaluation.runner retrieval --ks 3
HF_HUB_OFFLINE=1 .venv/bin/python -m evaluation.runner retrieval --methods rrf --ks 3
HF_HUB_OFFLINE=1 .venv/bin/python -m evaluation.runner retrieval --ks 1 3 5 10
# 每条省略run-dir时生成独立run_id，保持历史结果
HF_HUB_OFFLINE=1 .venv/bin/python -m evaluation.runner agent --case-id local_007 mixed_001 insufficient_001 --run-dir artifacts/day6/runs/my_agent --max-total-model-attempts 30
.venv/bin/python -m evaluation.runner judge --agent-run artifacts/day6/runs/my_agent --case-id local_007 mixed_001 insufficient_001 --run-dir artifacts/day6/runs/my_judge --max-total-model-attempts 6
HF_HUB_OFFLINE=1 .venv/bin/python -m evaluation.runner agent --case-id local_007 --without-local-rag --run-dir artifacts/day6/runs/my_ablation --max-total-model-attempts 10
.venv/bin/python -m evaluation.runner summary --retrieval-run artifacts/day6/runs/retrieval_before --agent-run artifacts/day6/runs/agent_core --judge-run artifacts/day6/runs/judge_core
.venv/bin/python -m scripts.build_day6_docs
```

同一run-dir只在配置与源码摘要均相同时断点续跑，已写入的用例（包括失败）不会自动重发；要重新运行失败题或重评现有报告，换一个run-dir。代码变化也必须新建run。新用户只运行核心批次时30+6=36次上限；组合更多命令时总预算是各批之和，CLI的上限是每个run，不能误以为跨目录全局限额。此次人工核对实际37/48。扩20题要显式提高--max-cases，且应另设足够的总模型尝试上限。

新版本冻结：`python -m evaluation.runner freeze --output evaluation/cases/corpus_v2.json`；原v1文件存在会拒绝覆盖。题集构建脚本同样保留旧版，变更版本须人工复核映射与修订记录，不可盲目用旧索引套新Chunk。

|交付|路径|
|---|---|
|固定语料、模型指纹、Collection审计|evaluation/cases/corpus_v1.json、corpus_v1.audit.json|
|20题与冻结依据|evaluation/cases/resq_eval_v1.jsonl、resq_eval_v1.meta.json|
|E1/E2原始记录与指标|artifacts/day6/runs/retrieval_before/|
|E3三类真实报告/状态/事件|artifacts/day6/runs/agent_core/|
|核心Judge输入、原响应与错误|artifacts/day6/runs/judge_core/|
|断言核验与人工清单|artifacts/day6/assertion_audit.json|
|原始失败、优化对照|artifacts/day6/failure_before.json、optimization/、runs/retrieval_rrf/、runs/agent_sql_retest/|
|消融与其Judge|artifacts/day6/runs/agent_ablation/、runs/judge_ablation/|
|K敏感性|artifacts/day6/runs/sensitivity/|
|全部实际用量/关键结果|artifacts/day6/delivery_summary.json|
|测试与环境日志|artifacts/day6/environment/|
|学习文档/源码汇总|docs/Day6_Evaluation_Learning_Guide.md、docs/Day6_Source_Code_Overview.md|

## 18. 可用于简历的真实表述

基于 Python/LangGraph 为技术研究Agent构建独立评测模块，冻结8篇文档/50个Chunk与20题；在12道本地题上比较BM25和Qdrant，二者Top-3命中均11/12，开发集RRF复测12/12、Recall从向量32.48%到40.08%；运行3类真实端到端任务，补充有界JSON Judge、断言级证据核查与121项回归测试。

面试应补充：全部标注/语义核验尚待人复核，RRF是开发集结果，样本不足以证明泛化、生产SLA或成本下降；Judge有UNKNOWN且漏过真实错误。不要写“准确率100%”“消除幻觉”或“生产效果提升若干百分比”。
