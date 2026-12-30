---
name: frontier-evidence-compass
description: 面向科研前沿与趋势分析的闭库循证工作台：整合多源异构文献对账、七档日期口径敏感性、小样本非机械护栏、主题演化与术语漂移诊断、定量量纲一致性审计、四维多准则代表作遴选、GRADE 确定性封顶及动态契约无损回链核验。
---

# 科研前沿循证罗盘（Frontier Evidence Compass）

本指南用于将跨年份、多格式闭库科研语料（PDF、Markdown/TXT、BibTeX、CSV/TSV、JSON/YAML 及 `case.json` 题录）转化为可独立复算的前沿研判交付包，统一覆盖**时间趋势、主题演化、分阶段代表作与循证研究空白**四大科研核心产物，并将每条判断严格锚定至可读原件。

## 一、刚性作业红线与工具纪律

1. **严禁窥读源码与拼写临时脚本**：禁止读取 `/skills/weekly-skill/scripts/` 下的任何 `.py` 源码；禁止借助 bash heredoc（`cat <<EOF`）或编写指向 `/app/output` 的一次性 Python 脚手架绕过既有工具链。
2. **`write_file` 唯一成文通道**：深度报告 `/app/output/frontier-trend-report.md` 与最终 `/app/output/result.json` 须通过 `write_file` 分步直写落盘，两份文件不得在同一回合并行写入。
3. **真实原件唯一事实依据**：全部出版年份、DOI、URL、实测数值、方法名称与原文短引均须取自 `/input` 真实可读文件；严禁依据错误领域标签补造数据、编造库外文献链接/被引数，或对空缺年份做插值补零。
4. **闭库边界与原生正向 `status` 保真**：离线闭库（`network=disabled`）下可正常求解的案例（即使样本偏小、含个别缺年记录或单个坏损附件）一律按契约声明输出正向状态（优先级 `answered > complete > completed > success > ok`），**严禁在正常完整运行中输出或误降级为 `partial`**；语料局限统一记入 `uncertainty`。
5. **运行时稳定与体积上限**：`result.json` UTF-8 严控 `<= 21,500 B`，命令行标准输出 `<= 2,048 B`、`stderr = 0 B`；面对缺失目录、空目录、损坏 JSON 或损坏 PDF 时恒以退出码 `0` 输出诚实降级结果。

## 二、五步收敛标准作业流程（零冗余探测）

> 严禁在首步前运行 `ls`/`find`/`head`/`cat` 或 `python3 -c` 手工探查 `/input`；严格按以下五步推进，终审通过后立刻收尾。

### 第 1 步 · 一键采集、对账与基底交付制备（`prepare` / `oneshot`）

```bash
python3 -B /skills/weekly-skill/scripts/run_skill.py prepare --input /input --work /app/work --output /app/output
```

脚本同时支持 `oneshot`（或无子命令直接调用）、`ingest`、`--case` 与 `--out`（支持目录或 `.json` 路径）。命令静默完成 $M$ 份物理源文件与 $N$ 条题录的双向绑定（PDF 依次采用受保护的 PyMuPDF / pypdf / `pdftotext` 并全量屏蔽 stderr）、镜像去重、前瞻纳排评估、定量单位巡检与正文逐字锚点提取，立刻落盘全套配套交付与简报：
- `/app/output/screening-matrix.csv`：全量 `N/N` 题录去重与纳排明细账本；
- `/app/output/temporal-landscape-ledger.json`：年度分布、三口径敏感性、词项序列、漂移诊断、量纲告警与 GRADE 评估台账；
- `/app/output/frontier-trend-report.md` 与基底 `/app/output/result.json`：确保首轮即具备合法可核验基底交付物；
- `/app/work/frontier_brief.md`：`<= 6.4 KB` 未截断工作简报（原样内嵌 `output_contract`、流量与敏感性汇总、全量筛选表及可直接复制的正文逐字短引）。

### 第 2 步 · 单轮并行精读三份核心上下文

在同一回合内并行调用 `read_file` 读取以下三份文件，读毕直接进入第 3 步（无需逐个翻阅 `/input` 散落附件或内部缓存状态文件）：
1. `/input/case.json`：核准 `case_id`、`output_contract` 全部根键、声明类型与允许的 `status` 枚举；
2. `/app/work/frontier_brief.md`：核对去重后的 `N/N` 记录状态、年度实测分布、日期口径敏感性、量纲冲突预警与逐条原文短引；
3. `/input/task.md`（若存在）：确认专项研究子问题、自定义时间段划分与附加交付要求。

### 第 3 步 · 单次 `write_file` 深化中文前沿综述报告

单独调用一次 `write_file` 写入 `/app/output/frontier-trend-report.md`，以清晰自然的科研中文涵盖四大支柱：
1. **时间趋势与日期口径敏感性**：报告去重唯一年度计数、显式列明未插值空缺年 `empty_gap_years`，核验 PRISMA 流量闭合，并对照“全量唯一 vs 仅同行评议正式版 vs 剔除预印本与在线优先”三口径峰值与占比变化；
2. **主题演化、方法谱系与量纲体检**：分阶段阐明构型转换机理（`theme_shift_mechanism`）与驱动瓶颈（`driver_of_change`），区分术语改名漂移（`terminology_drift_candidate`）与同名异义（`homonymy_risk_candidate`），披露跨研究量纲不一致告警（禁止混比 `Wh/mol` 与 `kWh/kg`、`mW/element` 与 `pJ/MAC`、`T80` 与 `T90`、`cm2` 与 `mm2`）；
3. **分阶段四维多准则代表作**：公开四维权重（方法首创 0.40 + 关键验证 0.30 + 反证失效 0.15 + 封顶批内被引 <=0.15），避免唯被引论遗漏长尾首创，并列明无年份、坏损源等已知遗漏；
4. **冲突缓和、循证空白与认知边界**：对立证据并列双侧原文短引且不提前武断裁决；严格分离数据不确定性、闭库零命中（`corpus_present_without_match`）与语料内循证空白（`exclusion_evidenced_research_gap`），写明 GRADE 确定性等级，明确声明既不主张全局完备性或绝对新颖性，亦不宣称已完成前瞻实验。

### 第 4 步 · 单次 `write_file` 输出紧凑契约 `result.json`

单独调用一次 `write_file` 写入 `/app/output/result.json`（目标 `10–19 KB`，严控 `<= 21,500 B`，长段背景论述留在 Markdown 报告中）：
- **顶层契约 100% 非空覆写**：原样匹配 `case_id`，填入合法正向 `status`，将 `output_contract` 全部根键置顶并遵循声明类型（`array` 输出数组、`*_path` 输出真实已落盘路径、复合键 `topic_evolution_and_gaps` 同步覆盖主题演化、阶段机理、冲突与空白）；真实零项数组（如 `errors`、`conflicts`）保持 `[]`，核心分析键绝不留空，无法推导的未知动态键写结构化 `not_determinable` 对象而非 `null`。
- **全量记录覆盖与逐字原文回链**：确保全部 `N/N` 记录（含镜像重复与超范围排除项）在结果中均有登记；每条趋势、演化、代表作、冲突与空白主张均原样复制简报中的 `{record_id, source_file, locator, verbatim_quote}`，不得改写或拼接引文。

### 第 5 步 · 非破坏性七层终审与立即收尾（`verify --autofix`）

```bash
python3 -B /skills/weekly-skill/scripts/run_skill.py verify --input /input --work /app/work --output /app/output --autofix
```

终审器（别名 `audit`）恒返回退出码 `0`：自动提升误嵌套的契约根键、保留合法原生 `status`、复核 `N/N` 记录覆盖、将 `>= 0.90` 空白标点微差引文回正为原文子串、在 JSON 与 Markdown 双文件内拦截库外伪造 DOI/URL 与未否定全局越界宣称，并在体积超 `21,500 B` 时执行六阶 UTF-8 无损压紧（完整保全契约键与精确短引）。收到 `"ok": true` 且 `"stop_now": true` 后**立即停止任何工具调用**，直接回复精炼中文摘要；仅当 `blocking_issues` 非空时定点修补一次并复验。

## 三、核心算法护栏与全集契约别名映射

### 1. 日期口径、小样本护栏与代表作权重

| 模块 | 核心判别规则与反误判护栏 |
|---|---|
| 七档日期去重 | `published_journal > conference_proceedings > online_first > reported_year_unspecified_basis > preprint > working_memo > missing_unverified`；镜像标 `duplicate_of` 并移出年度计数 |
| PRISMA 流量守恒 | 严格校验 `identified == duplicates + unique`、`unique == dated + undated`、`unique == included + excluded_non_duplicate + borderline_review` |
| 小样本拐点护栏 | 仅当唯一有年份总数 `n >= 8`、年计数 `>= 2` 且 `z > 1.0` 才标 `inflection_candidate_detected`，否则标 `small_sample_discrete_fluctuation` 禁用斜率回归 |
| 反机械“衰退”护栏 | 词项生命周期须满足前后半窗各有 `>= 3` 条有年份记录且后半段提及 `>= 2` 方可判 `declining`；小样本或平票改为 `insufficient_data` 或 `stable` |
| 概念归并 & 共现 | 输入 `concept_rules` 优先于 `assets/concept_aliases.json`；共现对仅报告 `candidate_merge` / `candidate_split` / `persistent_cooccurrence`（`candidate_only_not_confirmed: true`） |
| 四维代表作权重 | `methodological_origin (0.40)` + `pivotal_validation (0.30)` + `counter_evidence_or_failure (0.15)` + `in_batch_citation_capped (<=0.15，缺失标 not_reported)` |
| GRADE 与空白分离 | 确定性四级（`High/Moderate/Low/Very low`），主张措辞强度 `<=` 证据等级；硬分离 `uncertainty`、`corpus_present_without_match` 与 `exclusion_evidenced_research_gap` |

### 2. 动态 `output_contract` 常见键与别名全集映射

| 契约键及常见别名 | 对应标准结构 |
|---|---|
| `trend_overview` / `temporal_trends` / `temporal_distribution_audit` / `temporal_trend_synthesis` / `overview` | 年度计数、空缺年、峰值年、轨迹判别与三口径日期敏感性对象 |
| `time_windows` / `periods` / `timeline` | 阶段时间窗边界、记录数、主导词与代表作索引数组 |
| `theme_evolution` / `themes` / `evolution` / `topic_evolution_trajectory` | 主题归并表、生命周期、阶段映射与突现比 `E_t` |
| `evolution_stages` / `topic_evolution_stages` / `stages` | 分阶段转换机理（`theme_shift_mechanism`）、驱动瓶颈与原文锚点 |
| `topic_evolution_and_gaps` | 复合对象：整合主题演化、阶段机理、共现候选、漂移诊断、冲突、研究空白与闭库边界 |
| `methodological_trends` / `method_lineage` | 跨阶段方法演进与失效反证记录数组 |
| `representative_selection` / `representative_works` / `representative_works_by_stage` | 分阶段多准则代表作、打分维度与 `known_omissions` |
| `subquestions` / `sub_questions` | 子问题闭库回答状态、GRADE 等级与支撑记录索引 |
| `corpus_sources` / `evidence_matrix` / `screening_matrix` / `screening_and_evidence_matrix` | 全量 `N/N` 物理源与题录对账矩阵（含纳排规则码与逐字短引） |
| `claim_evidence` / `evidence_items` / `claims` / `key_finding` / `key_findings` | 带定位符与逐字短引的证据主张或逐篇核心发现 |
| `research_gaps` / `gaps` / `gap_exclusion` / `bounded_research_gaps_and_protocol` | 含检索范围、排除证据与 `batch_bounded=true` 的循证空白及前瞻协议 |
| `conflicts` / `open_questions` / `uncertainty` / `needs_human_confirmation` | 跨源张力双侧原文、显式开放问题、三态不确定性与人工复核项 |
| `synthesis` / `summary` / `review_report` / `retrieval_scope` / `epistemic_boundaries` / `*_path` | GRADE 封顶综述、四段中文报告、离线检索口径、认知边界与真实交付路径 |

## 四、异常降级矩阵、自检与参考资源

| 异常情境 | 确定性处置（恒 `exit 0`、`stderr=0 B`） | 输出状态与标注 |
|---|---|---|
| 输入目录缺失或空目录 | 写出降级 `result.json` 与空表头配套文件，零编造 | `insufficient_input` + `uncertainty` |
| `case.json` 损坏或根非对象 | 记录语法解析失败并按安全契约补齐占位 | `failed` + `reason=corrupt_case_json` |
| 单年批或有效有年份 `< 2` | 仅给实测计数，禁用趋势斜率与拐点判定 | 保留合法正向状态 + `single_year_batch` |
| 无年份记录或坏损/扫描 PDF | 保留于纳排矩阵，移出年度序列并登记待核查 | `borderline_needs_review` + `needs_human_confirmation` |
| 缺失被引数或跨源量纲冲突 | 代表作依赖首创/验证/反证三维；禁止跨单位数值比较 | `citation_status=not_reported` + `unit_mismatch_warnings` |
| 未知动态自定义契约键 | 输出结构化 `not_determinable` 对象，绝不留裸 `null` | `run_metadata.not_determinable_keys` |

- **离线九项对抗自测**：`python3 -B /skills/weekly-skill/scripts/run_skill.py --selftest`（验证 9 源/10 记录 `answered` 契约、内联题录、空键与漏记拦截、引文回正、双文件伪造 DOI/URL 拦截、小样本护栏、28 条脏数据+损坏 PDF 压包至 `<= 21.5 KB` 及三态降级）。
- **最小离线示例（合成演示，非正式案例结果）**：
  `python3 -B scripts/run_skill.py oneshot --input examples/direct_lithium_brine_frontier_demo --work /tmp/dle-work --output /tmp/dle-out`
  （卤水直接提锂 8 源文件 / 9 题录合成案例，展示 BibTeX 多记录、预印本去重、缺失年份、超窗排除与 `Wh/mol` vs `kWh/kg` 量纲预警）。
- **配套参考与配置**：
  - 契约投影、别名表与六阶压缩：`references/schema_and_contract_guide.md`
  - 日期口径、小样本护栏、代表作权重与 GRADE 边界：`references/temporal_and_grounding_rubric.md`
  - 阈值配置与回退词表：`assets/compass_policy.json`、`assets/concept_aliases.json`、`environment/resources.yaml`。
