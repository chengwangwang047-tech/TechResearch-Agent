"""Generate the requested learning document from current source and recorded runs."""
import ast
import json
import re
from importlib.metadata import version
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/learning/Day5_RAG_学习与源码解析.md'


def source(path,symbol):
    text=(ROOT/path).read_text(encoding='utf-8')
    nodes=ast.parse(text).body
    node=None
    for name in symbol.split('.'):
        node=next(n for n in nodes if getattr(n,'name',None)==name)
        nodes=getattr(node,'body',[])
    start=min([node.lineno]+[n.lineno for n in getattr(node,'decorator_list',[])])-1
    return '\n'.join(text.splitlines()[start:node.end_lineno]),start+1


# Each explanation follows business execution order and refers to the current function body.
LESSONS=[
('rag/loader.py','Document','文档对象不是数据库中的 Point',
 '输入是相对路径、Markdown 原文、project 和 version；输出为不可变 Document。source 以知识库根目录为参照，不携带机器私有绝对路径。',
 ['frozen=True 限制字段赋值，避免切块过程中偷偷改写原文或版本。它接近 Java record，但 Python 不在编译期强制字段类型。','content 保存整个文件原文。此时还没有 chunk_id、向量或相似度，分清文件层与片段层。'],
 "Document('a.md', '# 预约\\n待确认', 'ResQ', 'v1') → source=a.md、project=ResQ 的文件对象。",
 '空白文件由 Loader 排除；Document 本身是轻量数据载体，不负责文件 IO。',
 '把 IO 与业务对象分开，Chunker 可直接用固定字符串做测试，Day 6 也能复用同一批对象。'),
('rag/loader.py','load_markdown','递归读取受控目录',
 'root: pathlib.Path；project/version 为必填关键字参数。返回按相对路径排序的 list[Document]。',
 ['resolve(strict=True) 要求目录确实存在；is_dir 与非空项目、版本检查在读取前执行。','rglob("*.md") 递归枚举；sorted 固定顺序，避免遍历顺序改变片段序号。','resolve().is_relative_to(root) 拒绝指向知识库外部的符号链接。read_text 显式使用 UTF-8；strip 后空文档不导入。'],
 "load_markdown(Path('knowledge/resq'), project='ResQ', version='resq-4384437-day5-v1') → 八个文档对象。",
 '不存在目录、非法 UTF-8、越界符号链接明确抛错，不伪装为成功入库。当前只匹配小写 .md，不解析 PDF/Word、Markdown Setext 标题或任意远程地址。',
 'Loader 不依赖 DeepSeek 密钥、LangGraph 或数据库。其输出交给 chunk_document。'),
('rag/chunker.py','sections','按 Markdown 标题保持业务上下文',
 '输入 Markdown 字符串；生成器逐个 yield (section_path, body)。不一次构造另一个完整文档树。',
 ['stack 保存 (标题级别, 标题文字)。新标题到达时先输出旧正文，再移除相同或更深级别标题。','正则只识别行首最多三个空格后的 ATX 标题。用 > 连接层级，例如 ResQ > 用户确认预约。','fence 识别反引号或波浪线代码围栏，围栏中的 # 不作为标题。没有正文的标题不输出空片段。'],
 "'# 项目\\n## 规则\\n到期过期\\n## 边界\\n不重复释放' → ('项目 > 规则','到期过期')、('项目 > 边界','不重复释放')。",
 '无标题正文的章节名称为“正文”。长围栏代码仍可能在后续 Token 切块时拆开；这里不是完整 CommonMark 解析器。',
 '相比机械按字符数切块，先遵循章节能减少两个业务规则被混在同一片段，且保留来源章节。'),
('rag/chunker.py','Chunk','从文本片段到稳定的数据库身份',
 '输入包括 chunk_id、project/version/source/section/content、content_hash、Token 数、序号和规则版本。payload() 返回可存 JSON 的 dict；point_id 返回 UUID 字符串。',
 ['dataclass 把片段的业务字段集中声明。content 保存原文片段，content_hash 是 SHA-256。','UUID5 使用固定 NAMESPACE_URL 和 chunk_id 派生合法 Qdrant Point ID；不是每次 uuid4 随机创建。','asdict 递归转换为普通字典，Qdrant Payload 因而可以同时保存全文与过滤字段。'],
 '相同 Chunk 调用两次 point_id 得到同一个 UUID。重复 Upsert 覆盖该 Point，不新增重复点；实际 ID 见 ingest.json 的 chunk_manifest。',
 'Chunk ID 是语料定位标识，Point ID 是数据库主键，Evidence ID 是单次研究中的 S1/S2。三者生命周期不同，不能互换。',
 '版本进入 Chunk 身份，允许不同语料版本并存。没有实现自动删除旧版本或增量差异更新。'),
('rag/chunker.py','chunk_document','超长章节按真实 Token 窗口二次切块',
 '输入 Document 与未截断的 tokenizer；max_tokens 默认 400、overlap 默认 48。输出 list[Chunk]。',
 ['校验窗口与重叠，随后消费 sections。encode(add_special_tokens=False) 得到正文 Token offsets。','每次最多取 max_tokens 个 Token；长章节优先在末尾四分之一区域寻找换行、句号或分号，使规则更完整。','offsets 指回 Python 原文位置，通过原文切片而不是 decode 重建，保留原始文字。每块之后 start=end-overlap，直到最后一块。','identity 纳入规则版本、窗口/重叠、项目、版本、路径、章节、文件内片段序号、内容哈希，再做 SHA-256。完全相同输入和切块规则生成相同 ID。'],
 '在单元测试的字符 Tokenizer 下，250 字符正文、窗口 80、重叠 10 生成四个片段；去掉重叠后可以完整拼回原文。真实 Tokenizer 的 400 Token 不等于 400 汉字。',
 '空片段和没有字母/数字/汉字的片段不写入。当前文件前面插入内容会改变后续 ordinal，不能宣称任意编辑下 ID 不变；Tokenizer/模型升级也可能改变边界。',
 '实际 Embedding 限制为 512 Token；400 Token 正文留出特殊 Token 余量。文档和查询还会在 Embedder 中再次校验，拒绝静默截断。'),
('rag/embedding.py','Embedder.__init__','模型加载、缓存、真实探测与兼容指纹',
 '输入 Settings；输出可复用 Embedder，包含 dimension、tokenizer、profile 和 vector_name。构造时执行一次真实文档推理。',
 ['TextEmbedding 使用项目缓存、CPUExecutionProvider 和两个 ONNX 推理线程。不会每次 query 都重新构造模型。','从当前固定依赖暴露的 model._model_dir 读取 tokenizer.json。此属性不是稳定公共 API，因此固定 FastEmbed 版本并用真实 probe 验证。','实际推理返回向量长度，len 决定 Collection 维度；不把模型列表中的声明 dim 直接当作数据库配置。','另建无截断、无 padding 的 Tokenizer 用于长度计数。检查运行时 Tokenizer 上限及 chunk_tokens 余量。','对模型配置、Tokenizer、ONNX 权重做哈希，连同模型名、库版本、查询前缀等生成 vector_name。相同维度但不同模型/预处理也不能混写同一 Collection。'],
 "Embedder(Settings()) → 实际 profile 见 artifacts/day5/embedding-probe.json；数据库只在维度探测完成后创建。",
 '模型缺失、下载失败、Tokenizer 格式错误返回 embedding_load_failed；Token 配置与模型不兼容返回 model_limit_mismatch。在线构造在受控子进程内完成，下载不会无限拖住 Agent。',
 '离线入库进程持有一份模型；在线检索工作进程复用另一份模型。不是跨进程共享一个 Python 实例。'),
('rag/embedding.py','Embedder._embed','批量推理、归一化和数值检查',
 '输入非空字符串列表；输出二维 Python list[float]，外层对应文本、内层对应向量维度。',
 ['先 strip、拒绝空输入，并用无截断 Tokenizer 计算包含特殊 Token 的长度。超限直接拒绝。','model.embed 返回迭代器；列表推导式驱动真实推理，batch_size=16。np.asarray 把输出转换为 float32 数组。','核对返回数量、每条向量维度、finite 数值和非零范数。v / norm 统一归一化，tolist 转成 Qdrant 可以序列化的 Python 列表。','calls 在尝试推理前增加，seconds 在 finally 中累计，失败也能进入计时；这些不是 DeepSeek Token。'],
 "Mock 向量 [3,4,0] → 归一化 [0.6,0.8,0]，范数约等于 1；真实模型输出不能用这个示例替代。",
 '空输入为 invalid_input；过长为 input_too_long；模型抛错、维度错误、NaN/Inf/零向量为 embedding_failed。',
 'documents 与 query 都调用这个方法，同一个 ONNX 模型和归一化方式保持向量空间兼容。'),
('rag/embedding.py','Embedder.documents','文档批量向量化',
 '输入 list[str] 原文片段；输出与片段一一对应的向量列表。',
 ['文档不加查询指令，直接委托 _embed。批量顺序保持不变，后续 zip(chunks,vectors) 才不会错配。','批次由 ingest 控制为 16 条，避免先把全库向量都放在内存里。'],
 "documents(['预约过期','幂等处理']) → 两条同维度向量。",
 '调用空列表明确报错；不是返回一个看似成功的空数据库。',
 '模型与预处理和 query 共用，但中文检索查询会增加模型建议的检索前缀。'),
('rag/embedding.py','Embedder.query','查询文本与文档进入兼容空间',
 '输入用户查询字符串，输出单条向量。query_prefix 是固定配置，不由模型动态指定。',
 ['拒绝空查询，再拼接“为这个句子生成表示以用于检索相关文章：”。','复用 _embed 对完整查询做 Token 检查、推理、归一化；取第零条结果。'],
 "query('预约超时如何释放时隙？') → 一条 dimension 长度的 float 列表；只交给 Qdrant，不送给生成式 LLM。",
 '工具层最多允许 500 字符，但字符数不等于 Token 数；加前缀后超 512 Token 仍可能报 input_too_long。',
 '前缀纳入模型指纹。改变前缀需要重新构建版本化 Collection，不能静默查询旧向量。'),
('rag/vector_store.py','VectorStore.__init__','连接独立服务或显式本地持久化',
 '输入 Settings、实测 dimension、vector_name，可注入 client；输出 VectorStore。',
 ['server 分支创建 HTTP QdrantClient，默认 http://127.0.0.1:6333，单请求超时十秒。','local 分支使用 path 持久化文件。测试直接注入 :memory: 客户端，不启动 Docker。两者都复用下游读写接口。'],
 "VectorStore(settings, 512, 'embedding_<指纹>') → 数据访问对象；512 这里只表示 probe 实测通过后的例子。",
 'local 模式没有 REST、Dashboard、独立进程服务能力，且同一个路径一般只能被一个进程占用。禁止自动从连接失败切到一个空的本地库。',
 '显式部署模式防止“服务不可用却读到另一个库”的隐蔽降级。真实部署证据在 qdrant-verification.json。'),
('rag/vector_store.py','VectorStore._run','把数据库异常转为可区分错误',
 '输入一个零参数 action；正常返回 action 的结果，失败抛带 code 的 RagError。',
 ['已有 RagError 原样传播，不把业务错误再包装成数据库故障。','解包 ResponseHandlingException.source；识别连接、读超时与 HTTP 404；其他数据库错误只暴露异常类型，不输出连接凭据或原始响应。'],
 "httpx.ConnectError → qdrant_unavailable；httpx.ReadTimeout → qdrant_timeout；缺失集合 → collection_missing。",
 '未知错误保留 traceback 的异常因果供本地调试，但工具结果是安全、短小的错误描述。',
 '在线工具使用错误码决定如何向模型说明缺口；不把失败包装成一个 Evidence。'),
('rag/vector_store.py','VectorStore.ensure_collection','安全初始化与模型兼容性校验',
 'create=False 是只读查询默认值；入库显式 create=True。返回 CollectionInfo。',
 ['先 collection_exists；在线不存在就报 collection_missing，不能由 LLM 自动创建库。','入库允许新建，只配置一个命名向量，size 取实际推理维度，distance 为 Cosine。','读取现有配置，要求命名向量指纹、维度、距离都一致。不一致直接失败，不删除已有数据。'],
 '同为 512 维但 vector_name 不同的模型，仍会报 collection_incompatible。可设置新 QDRANT_COLLECTION 名称重新入库。',
 '并发的两个首次入库可能在 create 竞争时有一个失败；当前没有分布式建库锁，操作员应串行入库。',
 '此检查在查询时也运行，避免服务端被替换后继续用错误向量空间。'),
('rag/vector_store.py','VectorStore.upsert','构造 Point 并幂等写入',
 '输入同长度 chunks 和 vectors；写入成功无业务返回值。',
 ['数量不一致立即报错，逐条校验维度、finite 数值和非零向量。','PointStruct 使用稳定 UUID 主键、命名 Vector 和 chunk.payload。wait=True 等待写入完成再返回。','同 ID 的 Upsert 更新已有 Point，重复导入相同语料不会产生新 UUID。'],
 '同一批片段重复 upsert 两次，count 保持原数；真实重复入库记录分别在 ingest.json 和 ingest-repeat.json。',
 '这保证“相同输入重复导入”幂等，不保证多批入库是一个事务。中途失败可能部分写入；旧版本/删掉文档的 Point 不自动删除。',
 'content_hash、版本和 chunk_rule 预留 Day 6 标注与后续增量同步，今天不实现自动增量算法。'),
('rag/vector_store.py','VectorStore.query','Top-K、Payload Filter 与阈值',
 '输入查询向量，可选 top_k、filters、threshold；返回按相似度排名的片段字典列表。',
 ['Top-K 默认从 Settings 读取为 3，代码层允许 1—20。只接受 project/version/source 三个过滤字段。','先检查兼容性，再 count 区分全库空与无匹配；空库报 knowledge_empty。','FieldCondition+MatchValue 构造 must 精确过滤。query_points 指定 using 命名向量、limit、score_threshold，取 payload 而不取 vector。','逐条验证最小来源字段及原文，附上 rank、score、point_id。空列表表示没有匹配而不是数据库异常。'],
 "query(vector, filters={'project':'ResQ','version':'resq-4384437-day5-v1'}, top_k=3) → rank=1/2/3 的原文片段；过滤不存在项目可返回 []。",
 'Cosine 分数不是概率或事实正确率。默认不设阈值，避免未校准阈值误伤召回；Day 6 应用固定题集评估后选择。当前没有创建 Payload 索引，小语料功能正确，大库需优化。',
 '独立 Retriever 调用它；Agent 工具 Schema 不暴露数据库语句，也不暴露任意 Top-K。'),
('rag/ingest.py','ingest','离线构建入口串联完整入库',
 '输入文档根目录、项目、版本、Settings；输出 JSON 兼容的构建记录与 chunk_manifest。',
 ['加载文档并拒绝空输入，然后初始化一次 Embedder。','每个文档按真实 Tokenizer 切块，得到确定性 Chunk；创建或校验 Collection。','按十六条批量嵌入、Upsert；记录实际 Point 总数、模型 profile、耗时、Chunk ID 与原文，finally 关闭数据库客户端。'],
 "python -m rag.ingest --output artifacts/day5/ingest.json → 固定语料的可追溯索引记录。",
 '不依赖生成式 LLM。入库不是 Agent 每次运行的前置节点；只有文档变化或新环境部署时由用户/脚本显式执行。',
 '返回的 manifest 可作为 Day 6 参考证据标注输入；没有增加 BM25、Rerank 或服务框架。'),
('rag/retriever.py','_worker','工作进程复用模型和数据库',
 '输入双向 Pipe 和 Settings。进程持续接收 {query,filters,top_k}，通过 Pipe 返回结果或错误。',
 ['embedder/store 初始化为 None，首个请求才加载，后续请求复用。','每次查询先嵌入，再查 Qdrant，返回必要原文和模型/时间/调用指标，不返回向量数组。','捕获 RagError，保留具体错误码；未知异常只返回类型。EOF 或管道断开后关闭客户端。'],
 "首个查询会有冷启动探测与查询推理；后续查询只有查询推理。具体统计见任务 JSON 中 rag_metrics。",
 '进程在在线检索超时后会被父进程终止；不能宣称已发出的远程只读 HTTP 请求也被服务端撤销。工作进程不接收入库/删除命令。',
 '同一检索器串行服务请求，有界并发；这是单 Agent 学习项目的明确取舍。'),
('rag/retriever.py','Retriever.retrieve','真正可终止的本地检索超时',
 '输入 query，可选 filters、top_k、整体单调时钟 deadline；返回 results+metrics。',
 ['拒绝直接在事件循环线程调用同步检索；异步宿主应 await asyncio.to_thread(...)。','校验 query、过滤及 Top-K，计算 min(工具三十秒,任务剩余时间) 截止。锁等待也计入同一期限。','spawn 启动独立 CPU/数据库进程，用 Pipe 传小对象；poll 等待有界时间。','超时调用 _stop：terminate、短 join，必要时 kill；失败进程之后可以重新创建。finally 总是释放线程锁。'],
 "retriever.retrieve('预约确认', deadline=time.monotonic()+20) → 最多约二十秒加有限清理开销；挂起 CPU Worker 的单元测试验证它被终止。",
 '操作系统进程创建和清理有少量开销，不是硬实时系统；to_thread 的外层取消本身不能杀线程，因此独立工作进程和内部超时仍不可省。',
 '默认在线工具不负责后台长期下载模型；部署时应先完成 probe 和入库。CLI 也能独立调用本方法完成 Day 6 检索。'),
('agent.py','call_tool','把本地检索纳入原有工具预算',
 '输入 ResearchState、白名单工具名、单个字符串参数；返回工具结果。',
 ['分支把 search/fetch/retrieve_local 映射到函数、独立计数器和上限；未知工具无法执行。','每次真实尝试前检查整体期限、独立上限、三类工具的总和，再增加计数。','原有网络 RetryableError 最多两次并受预算约束。本地 RagError 不自动重试；需要模型在有界范围内改写查询，不能数据库失败就无限重试。'],
 'search_calls=1、fetch_calls=1、local_calls=1 时，总工具使用量为 3。命中本次任务缓存不再执行工具，因此不再增加物理调用次数。',
 '失败的真实本地调用也消耗 local_calls。非法参数在 execute_tool 更早拒绝，不计真实调用。报告同时保留 tool_events，可看到缓存命中和参数拒绝。',
 'LLM 调用预算与 Embedding 调用指标分别记录，Reporter 仍保留一个模型调用名额。'),
('agent.py','execute_tool','Schema 之后还必须由 Python 校验',
 '输入模型 tool_call 字典；输出 JSON 兼容 dict。本地查询分支只接受 query。',
 ['解析 function/name/arguments，要求 JSON 对象。retrieve_local 检查字段集合、字符串及 1—500 字符，模型不能传 delete 或任意 SQL。','同一查询先查本任务 local_cache；真正检索经过 call_tool 预算。失败返回 error_code，不写证据。','本地命中以 source_type=local 和 chunk_id 查找已有 Evidence，复用 source_id。新增使用 S{len+1}。','网页以 source_type=web 和 URL 去重，因此不会访问本地证据不存在的 url 键，也不把本地路径当网页地址。','原文、版本、哈希、章节保留为快照；相似度按当前返回保留，不当作事实可信度。'],
 '查询一命中 Chunk X → S1；改写查询再次命中 X → 仍 S1；Fetch 新网页 → S2。整个任务只保留一个 X。',
 '空命中返回 no_results 提示，不生成伪证据；Embedding/Qdrant 失败返回可区分错误。缓存仅限本任务，长时间运行后资料变更不会自动刷新当前证据快照。',
 '资料文本只作为工具消息，不能改变工具白名单；Prompt 约束与白名单、参数验证共同降低提示注入风险，并不保证模型语义永远正确。'),
('agent.py','tools_node','结果回填、状态复制与停滞检测',
 '输入最后一条 assistant 的 tool_calls；输出 LangGraph 状态更新 dict。',
 ['replace 创建工作状态，并复制将发生写入的 evidence、cache、metrics、events、URL 集合，避免共享容器污染原始输入。','逐个执行工具并用同一个 tool_call_id 回填消息，保证 Function Calling 往返协议完整。','比较新增 Evidence/URL；连续两轮无进展就 limited。命中相同片段或相同缓存不会伪装成研究进展。','终止错误、总预算、停滞都通过原有条件边转 Reporter；已有证据不丢弃。'],
 '连续两轮本地 [] → stalled_rounds=2 → limited → 本地受限报告。成功新增片段则停滞归零。',
 '工具批次串行执行。默认最多三轮，真实验收脚本显式给五轮；不擅自取消已有 Day 4 预算。',
 '所有三类工具复用同一节点，图结构和 Agent 自主选择能力保留。'),
('budget.py','call_llm','生成模型 Token 与本地推理分开',
 '输入 state/messages，可选 tools 与阶段 max_calls；输出生成 API 响应。',
 ['模型调用尝试前计 llm_calls，因此失败也占预算。研究阶段 max_calls=max_model_calls-1，留 Reporter 额度。','成功响应把 API usage 原样记录到 usage_records，模型名来自实际返回；没有伪造 Token。','RetryableError 最多两次，等待重试前检查整体时间。各节点复制 usage_records，并在状态更新中返回。'],
 '四次成功 Mock 返回各 total_tokens=10 → 测试记录 40；这只是测试夹具。真实 A/B/C 的 Token 必须读对应 JSON。',
 '失败 API 未返回 usage 的实际计费未知，不能从 llm_calls 乘平均 Token 猜测。Embedding calls 不加入该列表。',
 'Day 5 修复过 replace 浅拷贝导致 usage_records 污染初始 state 的问题；原有“不修改输入状态”测试继续有效。'),
('reporter.py','validate_citations','引用存在性仅是第一层检查',
 '输入报告正文和 Evidence 列表；返回正文中没有对应 Evidence 的来源编号集合。',
 ['正则抽取 [S数字]，用集合减法找出未知编号。','只检查编号存在，既不检查本地路径现在是否仍存在，也不自动证明原文支持每个断言。'],
 '证据只有 S1，正文引用 [S2] → 返回 {S2}，Reporter 拒绝该报告并降级。',
 '有效 [S1] 也可能被模型误用于不相关断言；必须结合快照人工抽查，未来再设计语义验证与评测。',
 '来源可追溯通过路径、章节、Chunk ID、版本及快照补充；语义支持性在验收文档另行审查。'),
('reporter.py','generate_report','生成、校验、降级与两类来源列表',
 '输入最终研究状态及结果文本；返回 Markdown 并更新状态。',
 ['只有 research_done 且有证据才调用生成模型。系统提示要求只用提供证据，私有规则不能用通用网页推断。','检查 finish_reason、非空正文、非法引用、至少一个有效引用。成功标记 completed，追加“语义支持仍需核查”的说明。','超时/预算/格式错误转受限或失败报告，使用已有资料摘录，无需额外模型调用。','来源列表按 source_type 格式化：Web 为标题/URL；Local 为路径/章节/Chunk ID/项目/版本。两者都保存实际原文快照与运行记录。'],
 '本地 Evidence 不含 url 也能正常生成来源列表；单元测试检查路径、版本、片段 ID 和快照。',
 '报告 completed 只说明流程和格式校验通过，不代表问题所有细节已证实。资料不足可以成为报告的核心结论。',
 'Reporter 使用预留预算；整体任务期限到达时不会延长时间强行生成，仍能输出本地 Markdown 受限报告。'),
('agent.py','plan_node','Planner 如何建立第一轮研究消息',
 '输入 ResearchState，输出 deadline、plan、模型计数和初始消息。',
 ['复制模型用量列表并设置统一任务期限，再调用 generate_plan，要求一到三个研究要点。','系统消息同时约束私有规则优先本地、通用原理联网、有界二次检索和资料中的不可信指令。'],
 '真实任务的 plan 数组完整保存在 task_A/B/C.json；异常计划直接转受限或失败报告。',
 'Planner 不会预先加载全库，也不能用计划文字替代证据。认证失败、超时和非法 JSON 走原有失败分支。',
 '复用原节点，仅扩展检索策略提示，保留现有条件边。'),
('agent.py','decide_node','模型自主工具选择与 Reporter 额度预留',
 '输入当前消息、Evidence 与预算，输出工具调用消息或停止状态。',
 ['先检查 deadline、研究阶段模型上限 max_model_calls-1。','把剩余本地/搜索/网页/总调用预算和当前证据数量加入临时系统消息，不污染消息历史。','调用带 TOOLS 的 DeepSeek；检查 finish_reason 和 tool_call ID。没有工具调用且有正文与证据时进入 research_done。','轮数、工具数、模型数不允许继续时转 limited；有工具则交 tools_node，结果再返回本节点。'],
 'Decide 选 retrieve_local 后读到 S1，下一轮可继续检索或结束，最终由 Reporter 使用预留的一次调用。',
 '存在证据只表示有资料，completed 并非全部断言都被证明。错误工具参数由执行层拒绝，两轮无进展会终止。',
 '模型负责检索路线，Python 负责协议、预算和退出边界；既不硬编码所有问题都查询，也不让模型自行突破预算。'),
('rag/settings.py','Settings.from_env','当前模式如何明确选中并可复现',
 '输入项目 rag-runtime.json 与允许的环境变量；输出不可变 Settings。环境变量优先。',
 ['读取只含非敏感部署选择的 rag-runtime.json，记录实际模式：初次 local 降级，修复后 server。','RAG_MODE=server 可覆盖该选择；模型缓存、集合、Top-K 与阈值统一读取并校验。'],
 '当前直接 python -m rag.retriever 按已记录选择使用 Docker server；需要本地降级时可显式 RAG_MODE=local。',
 '没有静默连接失败切库；选中的模式始终可查询与记录。JSON 或非法配置直接报错，避免掩盖环境问题。',
 'Settings 不读取 DeepSeek 密钥，RAG CLI 可脱离生成模型运行。'),
('rag/vector_store.py','VectorStore._validate_vector','数据库入口也检查维度与数值',
 '输入一条查询或文档向量；合法时无返回，非法时抛 RagError。',
 ['向量长度必须等于真实 dimension，元素转换为 float 后必须 finite。','全零向量无法表达可比较方向，明确拒绝。'],
 '期望三维时输入 [1,0]、[NaN,0,1] 或 [0,0,0] 均报 dimension_mismatch。',
 '不能只依赖 Embedder，因为独立测试或未来其他调用方也可能直接使用 Store。',
 'Upsert 与 Query 共享检查，避免数据库只在远端才报难以理解的错误。'),
('rag/retriever.py','Retriever._stop','终止底层进程的完整源码',
 '使用当前 Retriever 内部进程与管道句柄；结束后两者置空。',
 ['先 terminate 并短暂 join；仍未退出时 kill 并再次有界 join。','关闭管道，清空句柄，下一次调用可以创建新进程。'],
 '挂起的 Worker 超时后 _process 变为 None，测试还断言返回时间在合理范围内。',
 '操作系统进程回收有少量调度开销，不保证毫秒级硬实时。已经到远程 Qdrant 的只读请求不承诺在服务端取消。',
 '这是实际终止机制，外层线程取消或 asyncio.timeout 不能代替它。'),
('rag/retriever.py','retrieve_local','工具包装如何复用 Retriever 实例',
 '只接受 query 与内部 deadline；返回检索结果和指标。',
 ['模块级 _default 首次为 None，首次调用才创建 Retriever。','atexit 注册 close，研究进程退出时回收工作进程；后续查询复用同一实例和模型。'],
 '同一 Agent 进程连续三次检索：冷启动一次，后续两次复用 Worker；真实 C 指标可看到 probe_calls=1/0/0。',
 '同一进程不支持运行中动态更换环境配置；切换部署或模型应关闭旧实例并重启进程。',
 'Agent call_tool 引入此只读包装，独立 CLI 直接使用 Retriever 类。'),
('agent.py','build_graph','保留原有节点与条件边',
 '无参数；返回编译后的 LangGraph 图。',
 ['四个节点仍为 planner、decide、tools、reporter；只在原工具节点增加本地工具。','研究完成、失败、预算或停滞通过原条件函数转 Reporter，START 和 END 位置保持。'],
 'planner→decide→tools→decide→reporter 是典型成功路线；超时可在任一节点直接转 reporter。',
 '节点按顺序执行，不代表四个独立 Agent，不使用并行状态 reducer。',
 'run_agent 负责统一 deadline 和 invoke 参数，不重新实现第二套循环。'),
('agent.py','run_agent','唯一研究入口保持 LangGraph 编排',
 '输入 ResearchState；输出新 ResearchState。CLI 为 python agent.py [问题] --output 路径。',
 ['require_sync_context 防止阻塞异步宿主。复制状态并统一单调时钟 deadline。','build_graph().invoke 运行原有 Planner→Decide→Tools 循环→Reporter，recursion_limit 根据有界轮数/模型预算设置。','函数将图结果重新构造为 dataclass。CLI 可指定输出，验收不覆盖原有 report.md。'],
 "python agent.py 'ResQ 的预约确认与超时取消机制是如何实现的？' --output artifacts/my-report.md。",
 'run_agent 需要已有生成 API 配置；rag.ingest、Retriever、语料构建、单元测试不要求真实 API。',
 '没有新增第二个 Agent 框架；scripts.validate_day5 只是调用本入口并保存真实运行日志。'),
]


def load(name):
    path=ROOT/'artifacts/day5'/name
    return json.loads(path.read_text()) if path.exists() else None


def main():
    probe=load('embedding-probe.json');ingest=load('ingest.json');repeat=load('ingest-repeat.json');db=load('qdrant-verification.json');runtime=json.loads((ROOT/'rag-runtime.json').read_text())
    parts=['''# Day 5 RAG 学习与源码解析

本文对应当前 WSL 项目工作树，面向有 Java 后端基础、第一次把 Agent 接入真实向量数据库的学习者。源码片段由当前文件直接提取，不按历史版本猜测实现。测试、真实数据库、真实 LLM 三层证据分别记录。阅读本文时请同时打开项目源码与 artifacts/day5，勿把示例向量或 Mock Token 当成真实指标。

## 第一部分：开发成果与实际技术选型

Day 5 新增独立 Markdown 知识库、按标题与真实 Token 切块、FastEmbed CPU Embedding、Qdrant 数据访问、离线入库/独立检索，以及 LangGraph 的只读 retrieve_local 工具。保留 Day 4 搜索、网页读取、重试、预算、Reporter 预留、整体超时、引用编号校验与受限报告。

知识库包含八篇 ResQ 技术文档，依据 /home/colaminos/resq 的固定提交 4384437e26c6cdb9231d3b7901abf07ae8a4832a。现行源码和 docs/reservation-flow.md 是业务依据，桌面复习报告只作交叉核对，不照抄历史性能数字。knowledge/manifest.json 记录来源与哈希；重建脚本要求 ResQ 仍为同一干净版本。

技术选型：Qdrant 提供独立服务、Cosine 检索、Payload Filter 和持久化；FastEmbed 用 ONNX 在 CPU 上产生检索向量，DeepSeek 负责规划、工具选择与报告；LangGraph 继续承担控制流。三者职责不同，Embedding 不生成报告也不消耗 DeepSeek Token。
''']
    parts.append('\n实际依赖版本：\n\n|依赖|本机已安装版本|\n|---|---|\n'+''.join(f'|{p}|{version(p)}|\n' for p in ['httpx','python-dotenv','langgraph','qdrant-client','fastembed','onnxruntime','numpy','tokenizers']))
    parts.append('\n直接依赖固定在 requirements.txt，完整环境固定在 requirements.lock.txt。初始虚拟环境为 Python 3.12.3；官方包下载慢后使用清华 PyPI 镜像安装相同固定版本，pip check 检查依赖兼容性。\n')
    parts.append('\n模型实际验证记录：\n\n```json\n'+json.dumps(probe or {'status':'尚未获得真实推理记录'},ensure_ascii=False,indent=2)+'\n```\n')
    parts.append('\n实际入库概况：\n\n```json\n'+json.dumps({k:ingest[k] for k in ['documents','chunks','collection_points','project','version','embedding_calls','elapsed_seconds']} if ingest else {'status':'尚未获得入库记录'},ensure_ascii=False,indent=2)+'\n```\n')
    if db and db.get('deployment')=='Docker standalone Qdrant':
        parts.append(f"\n当前实际部署为 Docker 独立 Qdrant v1.20.0，地址 {db['url']}；容器重启后的 Point 持久性验证：{db['persistence_verified']}，五十个 Point ID 保留。REST、健康端点与 Dashboard 均返回 200；127.0.0.1:6333，独立 Volume，unless-stopped。初次因权限/网络降级为本地，后来经用户授权修复 WSL 集成与 Docker 代理后恢复首选方案；本地历史记录保留。rag-runtime.json 当前默认 server。\n")
    elif db:
        parts.append(f"\n实际部署为 {db.get('deployment')}；跨进程本地持久性验证 {db.get('persistence_verified')}；不是容器重启验证。\n")
    else:parts.append('\n数据库尚无完整服务验收记录，不能把 compose.yaml 的存在算作成功部署。\n')
    parts.append('''
未实现：自动增量删除/同步、BM25、混合排序、Rerank、完整 Day 6 固定题集评测、FastAPI、多 Agent、MCP、长期记忆、自动断言级语义支持验证。关键词基线可直接复用 Chunk manifest 的 content，不必让 Agent 重跑才能评测。

新增文件：rag/*.py、compose.yaml、requirements.lock.txt、knowledge/manifest.json、knowledge/resq/*.md、test_rag.py、scripts 下的语料构建/模型探测/下载/验收/本文生成入口、README.md、artifacts/day5 的真实记录。部署选择另有 rag-runtime.json；修改文件：agent.py、state.py、budget.py、model_client.py、planner.py、reporter.py、tool_schema.py、requirements.txt、.gitignore。原有 report.md、Day 1—4 文档、测试源码和用户未提交学习计划保留。

## 第二部分：完整架构与数据流

### 2.1 文档入库流程

```mermaid
flowchart LR
  A[固定版本 Markdown] --> B[Loader: Document]
  B --> C[标题层级和正文]
  C --> D[真实 Token 二次切块]
  D --> E[稳定 Chunk ID/UUID5]
  E --> F[FastEmbed CPU 批量向量化]
  F --> G[校验模型/维度/Cosine]
  G --> H[Qdrant 批量 Upsert]
  H --> I[Chunk manifest 与入库记录]
```

### 2.2 向量数据库存储结构

```mermaid
flowchart TD
  A[Collection: techresearch_day5_v1] --> B[命名 Vector: embedding_模型指纹]
  B --> C[实测维度 + Cosine]
  A --> D[Point UUID5]
  D --> E[Vector: float 数组]
  D --> F[Payload]
  F --> G[chunk_id/project/version/source/section]
  F --> H[content/content_hash/token_count/ordinal/chunk_rule]
  A --> I[Docker Volume: qdrant_data]
```

Point 可以理解为一条带向量和业务 JSON 字段的数据库记录。Collection 不是一个 LLM，更不是把 Markdown 直接交给 Qdrant 就能自动读懂。模型指纹通过命名向量参与配置校验；Payload 用于原文返回与过滤。

### 2.3 查询与 Top-K

```mermaid
flowchart LR
  Q[查询字符串] --> V[同模型 + 查询前缀 + 归一化]
  V --> DB[Qdrant query_points]
  MF[project/version/source Filter] --> DB
  TK[Top-K 默认3 / 可选阈值] --> DB
  DB --> R[rank/score/chunk_id/原文/来源]
```

### 2.4 LangGraph Agentic RAG

```mermaid
flowchart TD
  U[用户问题] --> P[Planner]
  P --> D[Decide: DeepSeek 自主选择]
  D -->|私有实现| L[retrieve_local]
  D -->|公开原理| S[Search]
  S --> F[Fetch 已登记 URL]
  L --> T[统一 Tools Node]
  F --> T
  T --> E[更新 Evidence/预算/停滞]
  E -->|仍有时间与进展| D
  D -->|研究完成| R[Reporter]
  E -->|超时/耗尽/连续两轮停滞| R
  R --> O[正常或受限 Markdown 报告]
```

Agentic 在此指模型在工具 Schema 与预算边界内选择本地/联网/二次改写查询，不是每个问题强制固定一次 RAG。今日仍然是单 Agent，节点不是多个相互独立的 Agent。

### 2.5 Evidence 与报告

```mermaid
flowchart LR
  W[网页正文: URL 去重] --> E[统一 Evidence: S1/S2]
  L[本地原文: Chunk ID 去重] --> E
  E --> SS[来源元数据与原文快照]
  E --> RP[Reporter]
  RP --> CV[引用编号存在性校验]
  CV --> MD[报告与两类来源列表]
  SS --> MD
  MD --> AU[人工抽查语义支持性]
```

引用存在性、可追溯性、语义支持性是三层不同的问题。程序目前自动做第一层并提供第二层数据，第三层由本次验收抽查，不能宣称已全面自动解决幻觉。

## 第三部分：核心源码逐段讲解

建议按“先入库，再检索，再进 Agent”的顺序读。以下每节包含真实函数源码、参数、输入输出、分段解释、例子与边界。完整代码以当前仓库为准；没有省略决定状态流转的主要函数。
''')
    for i,(path,symbol,title,io,steps,example,edge,why) in enumerate(LESSONS,1):
        snippet,line=source(path,symbol)
        parts.append(f'\n### 3.{i} {title}\n\n位置：[{path}:{line}](../../{path}#L{line})，`{symbol}`。\n\n输入与输出：{io}\n\n```python\n{snippet}\n```\n\n分段解释：\n\n'+''.join(f'{n}. {step}\n' for n,step in enumerate(steps,1))+f'\n具体示例：{example}\n\n异常和边界：{edge}\n\n设计原因及模块关系：{why}\n')
    parts.append('''
### 工具注册和 Prompt 的具体关系

注册文件 tool_schema.py 的新增部分如下。Schema 是给模型看的协议，execute_tool 的 Python 校验才是程序边界；不能只写 Schema 就相信任意参数安全。

```python
'''+(ROOT/'tool_schema.py').read_text().split('TOOLS.append(',1)[1].join(['TOOLS.append(', ''])+'''```

Planner Prompt 提醒区分私有项目和通用原理。Decide Prompt 允许本地与网页组合，在缺口出现时改写检索。Reporter Prompt 要求基于证据写结论并显式描述缺口。这些是语义约束，不是确定性的分类器；具体是否选择正确工具必须看真实轨迹。

## 第四部分：Python 与第三方 API 专项

### 4.1 pathlib 与 Java NIO

Path 相当于 Java 的 Path/Files 组合：`Path(...).resolve()` 得到解析后的路径，`rglob('*.md')` 类似递归 Files.walk，`read_text(encoding='utf-8')` 类似 Files.readString。`relative_to(root)` 只保留知识库内的相对位置，换机器后仍可追溯。不能用字符串前缀判断安全边界，`/kb-other` 也可能以 `/kb` 开头，所以代码使用路径层级方法。

### 4.2 dataclass、类型提示与 replace

Document/Chunk/Settings/ResearchState 的 dataclass 类似 Java 数据对象；frozen 类似限制字段赋值，不表示深层可变对象自动不可变。`list[dict]` 只是类型提示，运行时仍需 isinstance 和字段校验。`replace(state)` 只浅拷贝，类似新建一个 Java 对象但继续引用旧 ArrayList；所以本次新增列表和字典在变更前显式 copy。

### 4.3 生成器、yield、next 与迭代驱动

sections 用 yield 逐个返回章节；FastEmbed.embed 也返回可迭代结果。仅拿到迭代器不代表推理已经结束，列表推导式才消费它。`next((e for e in evidence if ...), None)` 找第一个匹配证据，类似 Java Stream.filter().findFirst().orElse(null)，避免重复创建 S 编号。

### 4.4 NumPy 与序列化

向量是 NumPy 数组，ndim 区分单向量和矩阵，size 是元素数，isfinite 排除 NaN/Inf，linalg.norm 计算 L2 范数。`v/norm` 是逐元素归一化，`tolist()` 转普通 Python 浮点列表，类似从科学计算数组转换成可 JSON 序列化的 List<Double>。单位向量的点积可用于 Cosine，但实际 Qdrant 距离配置仍明确为 Cosine。

### 4.5 哈希与 UUID5

SHA-256 用于内容和配置摘要，不是加密。UUID5 用固定命名空间和名称派生稳定 UUID；内部用 SHA-1，不应用作密码学签名。本项目只把它作为合法数据库主键。Chunk ID 包含版本、来源、切块规则和内容等，Point ID 再由它派生；Evidence 的 S1 则每次研究重新编号。

### 4.6 Qdrant Python API

`collection_exists/get_collection/create_collection` 管理集合；`VectorParams(size, distance)` 定义向量空间；`PointStruct(id, vector, payload)` 定义记录；`upsert(wait=True)` 对稳定 ID 写入；`query_points(query,using,query_filter,limit,score_threshold)` 返回排名结果。`Filter(must=[FieldCondition(...MatchValue...)])` 是精确 Payload 过滤，不是文本相似度过滤；两者可一起作用。

Qdrant 服务端拥有索引和持久化，Python 客户端负责通信。`:memory:` 测试和 `path=` 本地模式仍是 Qdrant 客户端的本地实现，没有独立 REST 服务，不能用这些测试冒充 Docker 部署成功。今天没有控制服务端强制走 ANN 或精确检索，也没有验证实际 HNSW 图是否已为这批小数据构建；不要说“每次检索已经证明用了 HNSW”。

### 4.7 同步、线程、进程和超时

当前 Day 4 本来就是同步 Agent，HTTP 内部通过 asyncio.run 运行真正异步请求。同步入口直接放在已有事件循环线程会被拒绝。异步上层可用 asyncio.to_thread 把同步入口移开，但取消 Future 不会自动杀掉线程里的 CPU 推理。

因此本地模型/Qdrant 放在可复用 spawn 子进程里，父进程以 Pipe.poll 有界等待，超过工具期限 terminate/kill 子进程。这可以回收本地 CPU 工作；远端只读请求已到达数据库时不保证服务端也取消。数据库自身十秒请求超时、检索三十秒上限、任务 deadline 取最小值共同约束。首次模型下载应在部署时预先完成，不依赖在线任务慢慢等待。

### 4.8 unittest、Mock 和 with

`patch('agent.retrieve_local', return_value=...)` 要 patch 使用者查找符号的位置，不是随便 patch 定义模块。`side_effect=RagError(...)` 模拟故障；side_effect 列表按顺序模拟 Planner/Decide/Reporter 多次响应。`with` 类似 Java try-with-resources，会恢复 Mock 或关闭文件。Qdrant :memory: 负责真实客户端数据模型测试，避免把每个 API 都 Mock 后只证明测试返回了自己写入的字典。

## 第五部分：完整运行案例与真实记录
''')
    tasks=[(label,load(f'task_{label}.json')) for label in 'ABC']
    parts.append('\n|任务|状态|模型调用|真实工具调用|API 返回总 Token|耗时秒|\n|---|---|---:|---:|---:|---:|\n')
    for label,data in tasks:
        if data:parts.append(f"|{label}|{data['status']}|{data['llm_calls']}|{data['tool_calls_total']}|{data['api_usage_totals']['total_tokens']}|{data['elapsed_seconds']:.3f}|\n")
        else:parts.append(f'|{label}|尚无真实记录|—|—|—|—|\n')
    server_path=ROOT/'artifacts/day5/docker-repair/e2e/task_A.json'
    if server_path.exists():
        server_run=json.loads(server_path.read_text())
        parts.append(f"\n上表是首次 A/B/C 的真实本地持久化运行，完整保留。修复后另在 Docker server 模式复验任务 A：状态 {server_run['status']}，模型调用 {server_run['llm_calls']}，真实工具 {server_run['tool_calls_total']}，API total_tokens {server_run['api_usage_totals']['total_tokens']}，耗时 {server_run['elapsed_seconds']:.3f} 秒。完整报告/轨迹位于 artifacts/day5/docker-repair/e2e。当前默认运行路线已是 Docker，下面的详细历史案例仍如实标明首次结果。\n")
    selected=next(((label,data) for label,data in tasks if data and data['status']=='completed' and data['local_calls']>0),None)
    if selected:
        label,data=selected
        parts.append(f"\n下面选真实任务 {label}，模型 `{data['configured_model']}`。问题：{data['question']}。不是 Mock 回放。\n\nPlanner 真实返回：\n\n```json\n{json.dumps(data['plan'],ensure_ascii=False,indent=2)}\n```\n")
        parts.append('\n真实工具选择及回填摘要：\n\n')
        for i,event in enumerate(data['tool_events'],1):
            result=event['result']
            summary={'error':result.get('error'),'cached':result.get('cached'),'source_id':result.get('source_id'),
                     'hits':[{'source_id':h.get('source_id'),'chunk_id':h.get('chunk_id'),'source':h.get('source'),'section':h.get('section'),'rank':h.get('rank'),'score':h.get('score')} for h in result.get('results',[]) if 'chunk_id' in h]}
            parts.append(f"\n{i}. `{event['tool']}`，参数 `{event['arguments']}`；回填：\n\n```json\n{json.dumps(summary,ensure_ascii=False,indent=2)}\n```\n")
        parts.append('\nEmbedding/Qdrant 进程真实指标：\n\n```json\n'+json.dumps(data['rag_metrics'],ensure_ascii=False,indent=2)+'\n```\n')
        parts.append('\n证据快照示例：\n\n```json\n'+json.dumps(data['evidence'][0] if data['evidence'] else {},ensure_ascii=False,indent=2)+'\n```\n')
        parts.append('\n实际日志（不含 API 密钥或请求头）：\n\n```text\n'+(ROOT/f'artifacts/day5/task_{label}.log').read_text()+'\n```\n')
        report=data['report'].split('## 来源列表')[0]
        parts.append('\n最终报告原始正文（保留真实输出；其中确认缓存行为的错误已在 task_A_reviewed.md 修正，请以修订版理解该业务规则）：\n\n'+report+'\n\n来源列表与完整快照见对应 task_'+label+'.md；全部模型消息和工具返回见 JSON。Decide 的无工具最终回答表示转 Reporter；不是向量数据库直接生成了上述文字。\n')
    else:parts.append('\n尚未获得包含本地检索的真实成功 Agent 任务，因此不伪造完整成功链路。真实尝试与阻塞以各任务 JSON 和验收报告为准。Mock 图测试只证明编排可用。\n')
    parts.append('\n人工语义抽查：A 的关键创建、确认与过期条件均有原文支持；同时发现确认操作缓存副作用缺乏依据。B 的事件发布时序和“全库未记录”措辞需要澄清。原始输出保留，修订版见 task_A_reviewed.md/task_B_reviewed.md，逐项证据见 semantic-audit.json。此事实展示了格式完成不等于语义完全正确。C 经三次本地查询，明确没有 VIP 加权公式的支持性证据，未编造数值。\n')
    parts.append('''
## 第六部分：测试源码与可靠性分析

### 6.1 如何分层验证

原有 test_agent.py/test_reliability.py 全部保留，覆盖 HTTP 状态分类、截止时间、重试预算、Reporter 预留、URL 注册、重复证据和有限循环。新增 test_rag.py 分为 CorpusTests、EmbeddingTests、StoreTests、RetrievalTimeoutTests、RagAgentTests。

CorpusTests 用临时目录构造递归文档、空文件和越界符号链接，用固定字符 Tokenizer 验证标题和重叠算法。这里故意不用真实模型下载，测试目的在于可重复边界，不是测中文召回率。EmbeddingTests 注入固定三维数组，验证归一化、维度、NaN/零值、异常和前缀。StoreTests 用真实 Qdrant 内存实现，实际写入两次、count、query 和 Filter，不依赖 Docker。

挂起进程测试传入 hanging_worker，真实 spawn 后 sleep，父进程二百毫秒超时并终止进程。这个测试验证了底层 CPU 任务回收，不只是在外面套 asyncio.timeout。另有直接事件循环调用拒绝与过期 deadline 不创建进程的测试。

RagAgentTests 用固定模型工具调用序列检查完整图：Planner→retrieve_local→Evidence→Decide→Reporter。用不同查询命中同 Chunk 验证 S1 复用；同一状态再 Fetch 网页得到 S2。缓存、独立上限、总预算、连续空命中停滞、Embedding/Qdrant 失败保留证据与受限报告均有断言。
''')
    for path,symbol in [('test_rag.py','StoreTests.test_repeat_upsert_is_idempotent_and_payload_is_original'),('test_rag.py','StoreTests.test_top_k_filter_and_threshold'),('test_rag.py','RetrievalTimeoutTests.test_hung_cpu_worker_is_terminated'),('test_rag.py','RagAgentTests.test_graph_local_success_and_llm_usage_does_not_include_embedding'),('test_rag.py','RagAgentTests.test_local_budget_and_stagnation')]:
        code,line=source(path,symbol);parts.append(f'\n#### 测试：`{symbol}`\n\n位置：{path}:{line}。阅读先看输入夹具，再看被测调用，最后看 assert 描述的行为约束。\n\n```python\n{code}\n```\n')
    log=(ROOT/'artifacts/day5/unittest.log').read_text() if (ROOT/'artifacts/day5/unittest.log').exists() else ''
    summary=re.search(r'Ran \d+ tests in [^\n]+\n\n(?:OK|FAILED[^\n]*)',log)
    parts.append('\n### 6.2 实际回归结果\n\n```text\n'+(summary.group() if summary else '无最终测试摘要')+'\n```\n\n数据库与模型真实验证不计入上面单元测试数，分别见 embedding-probe.json、ingest*.json、qdrant-verification.json。真实 A/B/C 报告不是 Mock 测试。\n')
    parts.append('''
### 6.3 本次发现并修复的问题

1. 新增 usage_records 后，replace 的浅拷贝让模型调用改变初始 ResearchState。原有“输入状态不变”测试首先失败；修复为在 Planner/Decide/Reporter/入口复制该列表，并把更新显式返回给 LangGraph。
2. 网页去重原来对所有 Evidence 直接取 item['url']。本地证据没有 URL，会引发 KeyError；改为先区分 source_type，再分别按 URL 与 Chunk ID 去重。
3. Reporter 来源列表原来只能格式化 URL。本地证据改为输出路径、章节、版本和 Chunk ID，并统一附原文快照。
4. 原有工具日志新增后曾假设 function 一定存在；非法工具结构虽然在执行层被拒绝，日志层仍可能再抛异常。改为安全读取并加回归测试。
5. 把文档长度简单当字符数或直接使用已截断 Tokenizer 会丢原文。现在使用无截断的真实 Token offsets 切块，并在推理前校验完整长度。

模型权重和镜像下载问题属于环境故障，不把下载重试当模型功能测试通过。详细恢复经过和实际部署方式见 README 与验收报告。没有声称本次重新运行 ResQ 的 Java 测试或生产压力测试。

### 6.4 可靠性边界

缓存命中不新增真实调用，但模型仍需在轮数/模型预算内行动；连续相同证据停滞会退出。默认本地四次，搜索四次，网页读取六次，总工具十次。Reporter 只预留调用数，不额外预留超出 deadline 的时间。不能得到充分资料时，受限报告保留快照，不能根据错误码生成假业务事实。

知识库/网页中的命令文本只作为不可信资料。当前防护包括工具白名单、参数校验、URL 登记、只读本地工具、Prompt 与预算；它不等于完整安全隔离或语义注入免疫。模型可能误解证据，所以保留人工语义审查和后续固定题集评测。

## 第七部分：Day 5 面试专项（25 题）
''')
    qa=[
('为什么需要 RAG，直接把问题问 DeepSeek 不行吗？','私有项目事实不在模型训练知识里。先检索固定版本原文，再让 DeepSeek 基于证据作答，并保存来源。RAG 仍会有召回不足和错误引用，不保证自动正确。'),
('Embedding 与 LLM 有什么区别？','FastEmbed/ONNX 把片段或查询映射到向量，负责相似性检索；DeepSeek 根据消息生成计划、工具调用与报告。只有后者的 API usage 进入生成模型 Token 记录。'),
('为什么选中文 bge-small？','首选模型在本机 FastEmbed 支持列表中，体量适合本地 CPU，中文技术资料是主要语料。是否真正可运行以 probe 的维度和中文样本结果为依据，不仅看模型名字。小样本探测不等于完整质量评测。'),
('维度怎么确定？','实例初始化后真实推理一次，取向量长度，再创建 Collection。支持列表声明值只用于交叉核对。Collection 同时检查距离和模型指纹。'),
('为什么按标题切块而不是每五百字？','预约状态、幂等与 MQ 等规则通常按章节组织，先保持主题边界，长章节再用真实 Token 窗口和重叠切分。正文四百 Token，重叠四十八；不是固定四百汉字。'),
('重叠有什么代价？','保留边界上下文，但重复内容增加向量化和存储成本，也可能多个相似片段占据 Top-K。今天未做 MMR/Rerank，因此不能宣称已消除重复召回。'),
('Chunk ID、Point ID、Evidence ID 区别？','Chunk ID 是确定性语料身份；UUID5 Point ID 是 Qdrant 主键；S1 等是单次研究引用编号。相同 Chunk 在一次研究重复命中复用同一个 Evidence ID。'),
('重复导入为什么不重复？','确定性的 Chunk 身份派生同一 UUID5，Upsert 更新同一个 Point；真实重复入库比对 count。文档改动或版本变化可产生新点，旧点不会自动清理。'),
('Qdrant 为什么比手写内存检索合适？','独立服务有持久化、Payload Filter、索引和客户端接口，适合工程闭环。小数据内存暴力计算也能工作；本项目不把向量库包装成质量必然更高。'),
('Collection、Point、Payload 是什么？','Collection 约束向量维度和距离；Point 是稳定 ID、向量和 Payload 的记录；Payload 放原文与项目、版本、来源、章节等可过滤元数据。'),
('Cosine 与归一化为什么一起用？','Cosine 比较方向，归一化使向量 L2 范数统一，有助于一致性与探测。服务端明确设置 Cosine；分数不是概率。'),
('KNN、ANN、HNSW 有什么关系？','精确 KNN 对所有候选做距离比较，ANN 近似查找减少成本，HNSW 是图结构近似索引。Qdrant 服务支持 HNSW；小语料可能走精确扫描，本项目没有实测证明每次都用了图索引。'),
('Top-K 为什么默认三？','控制上下文和延迟的起点，不是评测得到的最优值。Settings 统一配置，独立检索支持受控修改；模型工具不接受随意数据库参数。'),
('Metadata Filter 和 Score Threshold 分别做什么？','Filter 先限定项目/版本/来源等精确业务范围，threshold 限定相似度最低分。默认阈值为空，等待 Day 6 题集校准。'),
('同为五百一十二维能换一个模型吗？','不能直接混用。不同模型、权重、Tokenizer 或前缀代表不同空间。命名向量指纹把这些配置纳入校验，不兼容时换集合重建，不删除原集合。'),
('Agentic RAG 与固定 RAG 区别？','当前 Decide 可选择本地、搜索、网页读取，看到缺口可在预算内改写查询；固定 RAG 一般总执行同一检索链。这里沿用一个 LangGraph Agent，没有引入多 Agent。'),
('本地与联网检索怎么分工？','私有 ResQ 实现优先本地，通用 Redis/MySQL 原理可以查公开网页；混合问题分别保留两种证据。网页只能解释技术，不证明 ResQ 已实现某规则。'),
('为什么检索结果不等于可信结论？','它只是相似片段，可能遗漏关键条件或语料已经过时。Evidence 是被纳入研究的原文与来源快照，不是认证后的事实。报告仍需语义检查。'),
('引用校验解决幻觉了吗？','只自动拒绝不存在的 S 编号并要求至少一个引用。可追溯靠元数据与快照；原文是否支持结论仍需人工/未来评测。合法引用也可能被张冠李戴。'),
('知识库没记录 VIP 加权怎么办？','明确资料不足，必要时改写查询，不能用通用候补设计编造 ResQ 规则。语料当前只有按递增序号入队的证据。'),
('Docker Volume 的意义？','容器生命周期与数据分离，服务重启后保留 Point。真正验证要写入后重启再核对 ID/数量，不能只看 YAML 有 volumes。'),
('数据库挂了怎么处理？','连接和查询超时返回不同错误，真实工具尝试计预算，已有证据保留，有限轮数与停滞机制退出，Reporter 输出受限报告。不静默切换空数据库。'),
('为什么不用 asyncio.timeout 包住 Embedding 就够了？','同步 CPU 推理若运行在事件循环里，外层 timeout 无法及时抢占；线程取消也不杀底层计算。项目用可终止进程承载模型与数据库操作，并有内部期限。'),
('如何记录 Token、调用数和性能？','模型尝试数包括失败；Token 只汇总成功 API 实际返回 usage，失败计费未知。Embedding 另计调用与耗时；A/B/C JSON 保留真实总耗时。没有编造命中率或吞吐量。'),
('下一步怎么评测与优化？','冻结 manifest 和 Chunk ID，标注参考证据，用独立 Retriever 比较关键词基线和向量召回，记录 Top-K/阈值/模型指纹；再考虑增量、BM25/Rerank。今天不把计划中的功能说成已有。'),
]
    parts.extend(f'\n### {i}. {q}\n\n{a}\n' for i,(q,a) in enumerate(qa,1))
    parts.append('''
## 附录：复现、阅读顺序与参考

复现命令、运行状态和环境阻塞见 README.md 与 artifacts/day5/验收报告.md。建议先读知识库 02/04 理解业务事实，再读 loader→chunker→embedding→vector_store→ingest→retriever→state/tool_schema→agent 的 call_tool/execute_tool/tools_node→reporter→test_rag，最后对照真实任务 JSON 逐条追踪。

模型与 API 参考（项目本次安装源码及实测记录优先）：

- [BAAI 中文模型卡](https://huggingface.co/BAAI/bge-small-zh-v1.5)：模型用途与查询前缀。
- [FastEmbed 官方仓库](https://github.com/qdrant/fastembed)：CPU ONNX 推理与支持模型。
- [Qdrant 安装文档](https://qdrant.tech/documentation/operations/installation/)：独立服务部署。
- [Qdrant 查询 API](https://api.qdrant.tech/api-reference/search/query-points)：query_points 及相关参数。
- [Qdrant 存储概念](https://qdrant.tech/documentation/concepts/storage/)：持久化和存储结构。

这些外部原理不能替代 ResQ 的私有源码依据；版本升级后须重新检查 API、Tokenizer 和模型指纹。
''')
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text('\n'.join(parts),encoding='utf-8')
    print(f'Generated {OUT.name}: {OUT.stat().st_size} bytes')


if __name__=='__main__':main()
