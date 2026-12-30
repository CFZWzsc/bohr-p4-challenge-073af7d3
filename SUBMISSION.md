# 科研前沿循证罗盘（Frontier Evidence Compass）提交说明

## 一、好任务：直面闭库科研前沿分析的四大真实失真

科研团队评估一个技术方向“演进到何处、由何驱动、代表作如何确立、真正空白在哪里”时，单靠关键词热度排序或检索前几篇摘要极易落入四类结构性误区：
1. **日期口径混杂与小样本误判**：将预印本与正式期刊重复计数、把空缺年份强行插值、或在每半窗仅有少数几篇文献时机械贴上“衰退”或“显著拐点”标签；
2. **术语改名与量纲混比**：同一机理在不同时期更换命名（术语漂移）被错当成全新主题，或直接对比 `Wh/mol` 与 `kWh/kg`、`mW/element` 与 `pJ/MAC` 等不可通约定量指标；
3. **唯被引排序偏倚**：仅按总被引遴选代表作，导致阶段早期方法首创或揭示关键失效边界的反证研究被高被引综述掩盖；
4. **检索盲区冒充研究空白**：在离线闭库条件下把“当前语料未命中”写成“全领域绝对空白”，或越界宣称全局完备性与已完成的前瞻实验。

本作品围绕上述真实痛点，构建了一套全离线、确定性、可独立复算且支持大语言模型五步深度综合的科研前沿分析 Skill。

## 二、好作品：六模块洁净架构与全量无损契约工作流

作品目录全部由纯 UTF-8 文本文件构成（无二进制附件、无网络请求、所有可选第三方 PDF/YAML 解析库均配备标准库降级隔离），核心采用 **6 模块洁净包 `scripts/compass_core/` + 薄路由 `scripts/run_skill.py`**：

- **`scripts/compass_core/archive_reader.py`（多格式闭库采集与对账器）**：同时兼容 `case.json` 内联/嵌套记录与物理源文件（PDF 多级静默解析、Markdown/TXT、BibTeX、CSV/TSV、JSON/YAML），按七档日期口径优先级（`published_journal > conference_proceedings > online_first > reported_year_unspecified_basis > preprint > working_memo > missing_unverified`）完成同 DOI/高相似标题镜像归并，落实 PRISMA 流量闭合守恒与前瞻纳排规则，并从正文非题录头段落抽取词边界精确逐字短引。
- **`scripts/compass_core/chronicle_metrics.py`（时间敏感性、小样本护栏与循证评估引擎）**：输出未插值年度直方图与三口径敏感性对照、受半窗样本数保护的生命周期与拉普拉斯平滑突现比、输入优先的概念归并、仅作候选的共现分析、术语漂移与同名异义诊断、定量端点量纲冲突巡检、四维多准则代表作评分（方法首创 0.40 + 关键验证 0.30 + 反证失效 0.15 + 封顶批内被引 <=0.15）、双侧原文并列的冲突缓和、GRADE 确定性封顶，以及不确定性 / 闭库零命中 / 循证空白三类硬分离。
- **`scripts/compass_core/contract_projector.py`（动态契约投影与配套交付生成器）**：兼容字典、列表与 JSON Schema 形态的 `output_contract`，内置覆盖 `key_finding`、`topic_evolution_and_gaps`、`evolution_stages`、`subquestions`、`corpus_sources`、`time_windows`、`research_gaps`、`methodological_trends`、`evidence_items` 等全集别名的顶层投影器，保真契约原生正向 `status` 枚举，同步产出 `screening-matrix.csv`、`temporal-landscape-ledger.json`、`frontier-trend-report.md` 与 `<= 6.4 KB` 工作简报 `/app/work/frontier_brief.md`。
- **`scripts/compass_core/grounding_verifier.py`（非破坏性七层终审与 21.5 KB 无损压包器）**：支持根键自动提升、`N/N` 全量记录覆盖核验、`>= 0.90` 引文标点微差自动回正、JSON 与 Markdown 双文件伪造 DOI/URL 拦截、否定语境感知防越界审计，以及保留全部契约键与精确原文子串的六阶 UTF-8 压缩（恒定 `<= 21,500 B`）。
- **`scripts/compass_core/diagnostics_suite.py` 与 `scripts/run_skill.py`**：支持 `oneshot`、`prepare`/`ingest`、`verify`/`audit --autofix`、`--input`/`--case`、`--output`/`--out` 及 `--selftest`，并在缺失、空目录、损坏 JSON 或损坏 PDF 下稳定返回退出码 `0` 与零 `stderr`。
- **配套规范与原创合成示例**：`SKILL.md`（完整 5 步无损操作指引）、`references/` 两篇方法与契约细则、`assets/` 策略与回退词表、`environment/resources.yaml`，以及原创卤水直接提锂（DLE）多格式合成示例 `examples/direct_lithium_brine_frontier_demo/`（含 BibTeX 多记录、预印本镜像、缺年备忘录与量纲差异）。

## 三、好效果：离线对抗验证与多形态回归检验（仅报告可复核实测，不虚构评测分）

1. **9/9 内置离线对抗自测全通过（`rc=0`、`stderr=0 B`、`stdout <= 2 KB`）**：覆盖 9 源/10 记录原生 `answered` 契约保真、内联题录多契约兼容、空键与漏记拦截、伪造引文拦截与 `>= 0.90` 自动回正、双文件伪造 DOI/URL 阻断、全局越界宣称拦截与合法否定边界放行、小样本反机械“衰退”护栏、28 条脏记录叠加损坏 PDF 压包至 `<= 21,500 B` 且 28/28 全覆盖，以及缺失/空壳/损坏 JSON 三态优雅降级。
2. **多源与内联跨案例实测一致**：在原创卤水直接提锂示例、固态电解质多源示例及内联 CAR-T/CRISPR 合成案例上均一次性输出契约齐全、PRISMA 闭合、引文全核验且体积 `<= 21,500 B` 的结构化结果与全套可复算配套文件。
3. **单包静态规范与三态冒烟全绿**：通过仓库单包校验（0 错 0 警）、`normal / missing / empty` 三态离线冒烟、零 `__pycache__` 与零未受保护可选依赖检查。
