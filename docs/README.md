# 文档与本地归档

README 面向首次使用项目的人；本目录按用途保存深入学习资料与阶段复盘。除本索引外，以下学习/报告目录由 `.gitignore` 忽略，文件保留在本机，不随新的 Git 克隆分发。

## 分类

| 路径 | 内容 |
| --- | --- |
| `docs/learning/` | Day 4 可靠性、Day 5 RAG、Day 6 评测、Day 7 服务化学习文档 |
| `docs/reports/` | LangGraph 迁移、Day 6 评测、Day 7 开发与验收总结 |
| `docs/source/` | Day 6 评测源码汇总、当前 Agent/服务/MCP 的完整源码学习快照 |
| `docs/plans/` | 每日开发与学习计划 |
| `artifacts/day5/` | Day 5 验收报告、Docker/WSL 修复记录、调研 A/B/C、原始 JSON 与日志 |
| `artifacts/day6/` | 冻结实验的逐题结果、真实研究/Judge 报告、对照与消融、失败记录 |
| `artifacts/day7/` | 真实接口/SSE、重启持久化、MCP 及完整回归的验收记录 |
| `artifacts/research/manual/` | 整理前根目录 `report.md` 的原始报告 |
| `artifacts/maintenance/` | 后续工程检查、归档完整性与干净文件副本验证 |

原始报告与 JSON/日志保持同一实验目录，防止历史 `report_path`、快照和核验脚本失去对应关系。资料归类不删除实验结果，也不重新评测或修改既有指标。

## 本地学习入口

| 阶段 | 学习文档 | 总结/证据 |
| --- | --- | --- |
| LangGraph | `reports/LangGraph_Migration_Report.md` | 迁移对照、状态轨迹与原提交引用 |
| Day 4 | `learning/Day4_工程可靠性学习文档.md` | 预算、超时、重试、证据与故障注入 |
| Day 5 | `learning/Day5_RAG_学习与源码解析.md` | `../artifacts/day5/验收报告.md`、Docker/WSL 修复记录 |
| Day 6 | `learning/Day6_Evaluation_Learning_Guide.md` | `reports/Day6_Evaluation_Report.md`、`source/Day6_Source_Code_Overview.md` |
| Day 7 | `learning/Day7_Learning_Guide.md` | `reports/Day7_Development_Acceptance_Report.md`、`source/TechResearch-Agent_Source.md` |

表格中 `learning/`、`reports/`、`source/` 路径相对于本目录；`artifacts/` 位于项目根目录。资料中的运行命令仍从项目根目录执行。

阶段资料反映当时的实现与验收环境；当前启动方法和实际代码以项目 README 与源码为准。

## 生成与检查

```bash
make source
# 输出：docs/source/TechResearch-Agent_Source.md

make check
# 不依赖本地学习资料或历史 artifacts，也不触发真实模型调用
```

Day 5/6 文档生成脚本仍可读取本机保留的原始实验数据，写到新的分类目录。若本机保留了 Day 6 实验，可离线重算保存的指标并检查归档；默认生成新的检查文件，不覆盖历史结果：

```bash
.venv/bin/python -m scripts.validate_day6_artifacts
```

## Git 规则

版本库保留源码、测试、依赖锁、配置模板、部署配置、示例知识库、固定评测题集和本索引。学习资料、原始运行产物、报告、缓存、数据库、虚拟环境与真实 `.env` 保留在本机并忽略。

已经跟踪的资料需要先从 Git 索引取消跟踪，`.gitignore` 才会对后续修改生效。本次使用只移除索引的方式完成整理；本地文件和旧提交历史均保留，没有清理 Git 历史。

忽略不等于备份。本地资料若需要跨机器保存，应另行备份；`make source` 只能重建源码快照，不能重建未保存的真实模型响应或完整学习笔记。新的真实验收请选择全新的输出目录。
