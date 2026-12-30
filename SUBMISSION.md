# SUBMISSION — Chrono Frontier Lens (v3.0.0)

## 好任务

科研团队判断某一方向的时间演变与待解瓶颈时，常被三类偏差误导：将检索排序等同于研究前沿、将同名异义或术语更替误判为新主题、以及将本地检索遗漏误称为领域空白。本作品面向“研究前沿与趋势分析”任务，围绕封闭文献语料提供可复算的年度统计、突变检测、主题生命周期追踪、分阶段代表作遴选以及带排除证据的空白与冲突审计，确保每条结论均可回链至原始记录与定位符。

## 好作品

`chrono-frontier-lens` 是一个完全离线、零外部网络依赖、仅需 Python 3.10+ 标准库的 4 轮 Harbor-strict 确定性 Skill（PDF 文本层解析使用可选受保护的 `pypdf`/`fitz` 回退）。

- **Turn 1（单条 CLI 全量交付）**：运行 `python3 scripts/run_skill.py --input /input --work /app/work --out /app/output`（亦支持 `--case <path>` 及 `input.json`），一次性生成压缩后的 `result.json`（严格 `<= 18,500` UTF-8 字节）、`frontier-trend-report.md`、`screening-matrix.csv`、`temporal-landscape-ledger.json` 以及紧凑摘要 `/app/work/brief.md`（`<= 4,500` 字节）。
- **Turn 2（审阅摘要）**：调用 `read_file` 阅读 `/app/work/brief.md`，核对记录总数、去重与年份口径分布、Kleinberg 突变区间及待人工复核项。
- **Turn 3（可选微调覆盖层）**：仅在需要补充范围限定或人工复核提示时，写入小型 `/app/work/agent_overlay.json`（`<= 2,500` 字节），不重写完整 `result.json`。
- **Turn 4（无损定稿）**：运行 `python3 scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output`，无损合并覆盖层并校验体积上限、终止状态及全部伴随文件。

核心方法与工程特性：
1. 多格式语料摄入（`case.json` / `input.json` / `sources/` 下 `.json`、`.md`、`.txt`、`.bib`、`.csv`、`.pdf`）与四档年份口径区分（`published` / `online` / `preprint` / `undated`）。
2. 两状态动态规划 Kleinberg 突变区间检测、概念别名归并及生命周期分类（`emerging` / `expanding` / `stable` / `contracting` / `dormant`）。
3. 兼顾概念覆盖度、引用数与时效性的分阶段代表作遴选，并显式记录被省略的候选编号。
4. 基于原文片段与 JSON/文件定位符的空白与冲突回链，严禁捏造未在语料中出现的指标。

## 好效果

本包已通过以下本地离线验证（不含任何虚构线上基准分）：
- 内置 `--selftest` 自检套件覆盖语料摄入、预印本/期刊去重、突变区间计算、体积压缩上限及 Turn-4 覆盖层合并。
- 四拓扑 Turn-1 冒烟测试覆盖 `/input/case.json`、`/input/input.json`、`examples/direct_lithium_brine_frontier_demo` 演示语料以及 `--case` 显式参数调用。
- 代码保持轻量模块化结构，静态检查零错误，无缓存字节码或临时产物残留。

适用边界：仅对当前输入目录内的材料负责；缺失年份的记录不计入年度斜率，本地未检出不代表全球研究空白。
