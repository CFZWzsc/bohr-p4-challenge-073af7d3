# SUBMISSION — Chrono Frontier Lens (v4.0.0, Wave-4 R0034)

## 好任务

科研团队判断某一方向的时间演变与待解瓶颈时，常被三类偏差误导：把检索排序等同于研究前沿、把术语更替或同名异义误判为新兴主题、以及把封闭语料内的未检出误称为领域空白。本作品围绕“研究前沿与趋势分析”提供可复算的年度分布、Kleinberg 突变检测、概念生命周期与共现候选追踪、分阶段代表作遴选以及带排除证据的空白与冲突审计，并确保每条结论均可回链至原始记录定位符与原文片段。

## 好作品

`chrono-frontier-lens` v4.0.0 是一个完全离线、零外部网络依赖、仅使用 Python 3.10+ 标准库的分轮次（Split-Turn LLM）确定性 Skill，针对前序版本的两项缺陷完成专项修复：彻底消除输出中的主机绝对路径泄漏，并将 `evidence_matrix` 与 `evidence` 从截断输出恢复为 **100% 全量记录覆盖**。

四轮协同工作流：
- **Turn 1（单条 CLI 分块提取，`status="partial"`）**：运行 `python3 -B scripts/run_skill.py --input /input --work /app/work --out /app/output`，执行多格式摄入、四档年份口径归类、DOI/标题去重、两状态 Kleinberg 突变检测、生命周期与共现计算，输出 `/app/work/chrono_lens_brief.md` 及多个 `chrono_lens_chunk_*.json`（每片严格 `<= 6 KB`），并落盘 `status="partial"` 的安全网交付物（含 100% 覆盖的 `evidence_matrix`）。
- **Turn 2（读取紧凑分块）**：Agent 依次调用 `read_file` 阅读简报与各分块文件，核对记录总数、年份口径、突变区间及原文引句。
- **Turn 3A / 3B（受控尺寸深度综合）**：写入紧凑结构化综合 `/app/work/chrono_lens_synthesis.json`（`<= 10.5 KB`）及前沿演化与开放问题评述 `/app/work/chrono_lens_review.md`（`<= 10.5 KB`），严格基于分块事实撰写。
- **Turn 4（无损定稿与立即终止）**：运行 `python3 -B scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output`，合并确定性统计与 Turn-3A/3B 综合、核验数值与逐字引文、执行主机路径清洗、将状态由 `"partial"` 提升为正终止态 `"answered"`、确保 `result.json` 位于 `100..20,500 B` 且无截断，并输出 `{"ok": true, "signal": "DONE_STOP_NOW"}`。所有 CLI 入口均具顶层异常兜底，保证退出码恒为 `0`。

## 好效果

本包已在本地离线环境完成全部工程校验（不含任何虚构线上基准分）：
- 静态检查 `pyflakes` 零错误，无缓存字节码与临时文件残留。
- 内置 `--selftest` 完整覆盖四轮链路：Turn-1 `status="partial"` 与分块尺寸上限、预印本/期刊去重、Turn-3A/3B 合并、Turn-4 `status="answered"` 与 `DONE_STOP_NOW`、100% `evidence_matrix` 覆盖以及零主机路径泄漏。
- 严格遵循离线封闭语料边界：缺失年份记录不计入年度斜率，本地未检出不宣称为全球研究空白。
