# 动态契约投影、字段别名映射与字节守恒手册

本手册规范 `frontier-evidence-compass` 在离线闭库模式下处理多态输入与动态 `output_contract` 的全套映射规则，确保零字段遗漏、零误降级、零编造且严格满足 `result.json <= 21,500 B` UTF-8 体积上限。

## 1. 输入字段多别名归一化（`case.json` 与物理源文件）

脚本 `scripts/run_skill.py` 在读取 `/input/case.json` 及物理源文件（PDF/MD/TXT/BibTeX/CSV/TSV/JSON/YAML）时，自动按优先级识别全部常见学术字段别名：

| 规范概念 | 支持的输入键别名 | 缺失处理 |
|---|---|---|
| 案例标识 | `case_id`、`caseId`、`id` | 缺失时降级为 `unknown` |
| 研究主题/问题 | `research_question`、`topic`、`research_topic`、`question`、`field`、`domain`、`objective` | 回退至 `/input/task.md` 首行正文 |
| 题录记录集合 | `records`、`corpus_records`、`literature_records`、`papers`、`documents`、`literature`、`sources`、`items`、`known_works`、`prior_works`、`candidates`、`search_results`、`screening_records`、`bibliography`、`entries`；以及深度 `<= 7` 递归发现 | 若无内联数组，则自动展开多记录 JSON/CSV/BibTeX 与独立源文件 |
| 记录标识 | `record_id`、`source_id`、`paper_id`、`id`、`cite_key` | 分配确定性编号 `REC-01` 起 |
| 核心文本与发现 | `title`/`name`、`abstract`/`summary`、`key_finding`/`finding`/`main_finding`、`methods`、`limitations`、`notes`、`raw_snippet` | 与物理源文件正文按路径/DOI/标题自动关联 |
| 年份与日期口径 | `year`/`pub_year`/`publication_year`/`date`/`published`；`year_basis`/`date_basis`/`publication_stage` | 无法解析 1800–2100 四位年份时置 `null` 与 `missing_unverified`，绝不猜测补填 |
| 被引计数 | `citations`/`citation_count`/`cited_by`/`cited_by_count` | 缺失时置 `null` 并标 `not_reported`，不补 `0` 误导排序 |
| 概念归并规则 | `concept_rules`、`theme_rules`、`concept_groups`、`synonym_rules`、`thesaurus`、`synonyms`、`hierarchy`、`term_groups`（含 `task.md` 内 JSON 块） | 输入声明严格优先于 `assets/concept_aliases.json` |
| 阶段时间窗 | `periods`、`period_plan`、`stages`、`time_slices`、`time_windows`、`year_bins`、`period_bins`（含 `task.md` 声明行） | 缺失时按年份跨度均匀切分（最多 4 窗） |
| 前瞻纳排协议 | `screening_protocol`、`prospective_protocol`、`protocol`、`search_protocol`、`screening`、`filters` | 自动应用年份上下限、排除词、必需词与文献类型规则 |

## 2. `output_contract` 多形态解析与顶层别名映射

支持四种契约形态：键值对映射、字段名数组、对象列表及 JSON Schema（含 `properties`/`required`）。以下全部常见契约根键均自动投影至 `/app/output/result.json` 顶层并匹配声明类型（`object`/`array`/`string`）：

| 契约键 / 常见别名 | 规范产出内容 | 类型自适配说明 |
|---|---|---|
| `trend_overview`、`temporal_trends`、`temporal_distribution_audit`、`temporal_trend_synthesis`、`trend_summary`、`overview` | 年度唯一计数、空缺年、峰值年、突发年、轨迹判别与三口径日期敏感性表 | `object` |
| `time_windows`、`periods`、`timeline` | 阶段时间窗边界、记录数、记录列表、主导词与代表作索引 | `array[object]` |
| `theme_evolution`、`themes`、`evolution`、`topic_evolution`、`topic_evolution_trajectory` | 主题归并表（含 `merge_rule.source`、突现比、生命周期、阶段映射） | 按契约输出数组或含演化轨迹的复合对象 |
| `evolution_stages`、`topic_evolution_stages`、`stages` | 分阶段演化机理（`theme_shift_mechanism`、`driver_of_change` 与原文锚点） | `array[object]` |
| `topic_evolution_and_gaps` | 复合对象：同时覆盖主题演化、分阶段机理、共现候选、漂移诊断、研究空白、冲突缓和与闭库零命中边界 | `object` |
| `methodological_trends`、`method_lineage`、`method_trends` | 跨时间窗的方法谱系推进与失效边界记录 | `array[object]` |
| `representative_selection`、`representative_works`、`representative_works_by_stage`、`representative` | 分阶段四维多准则代表作、权重说明与已知遗漏清单 | `array[object]` |
| `subquestions`、`sub_questions` | 研究子问题拆解、闭库回答状态、GRADE 等级与支撑记录索引 | `array[object]` |
| `corpus_sources`、`evidence_matrix`、`screening_matrix`、`screening_and_evidence_matrix`、`source_materials` | 全量 `N/N` 题录与物理源对账表（含去重、纳排规则码、定位符与原文短引） | `array[object]` |
| `claim_evidence`、`evidence_items`、`claims`、`evidence_claims`、`evidence` | 趋势/演化/代表/空白四类可核验主张与逐字引文回链 | `array[object]` |
| `key_finding`、`key_findings`、`findings` | 去重后逐篇核心发现、定位符与逐字原文短引 | `array[object]` 或 `string` |
| `research_gaps`、`gaps`、`gap`、`bounded_research_gaps_and_protocol` | 循证空白清单（附检索范围、排除证据、前瞻协议与认知边界） | `array[object]` 或 `object` |
| `gap_exclusion` | 每条空白的 `search_scope`、`exclusion_evidence`、`batch_bounded=true` 与 `external_check_required=true` | `array[object]` |
| `conflicts`、`contradictions`、`conflicting_evidence` | 跨源张力双侧原文并列、生命周期背离与共现候选（绝不提前武断裁决） | `array[object]`（真实无冲突时允许 `[]`） |
| `open_questions`、`open_question` | 语料原文显式写出的开放问题线索与精确子串引文 | `array[object]` |
| `uncertainty`、`uncertainties`、`data_and_method_uncertainties`、`notes` | 缺年、坏损文件、小样本波动、单位混杂等数据与方法不确定性 | `array[object]` |
| `needs_human_confirmation`、`human_confirmation`、`questions` | 需人工核验或外部数据库复核事项清单 | `array[object]` |
| `synthesis`、`summary`、`report`、`review_report` | 受 GRADE 封顶的综合趋势结论与四段中文综述 | `object` 或 `string` |
| `retrieval_scope`、`scope`、`search_scope` | 离线声明检索式（`executed_online=false`）、批内命中数与纳排口径 | `object` |
| `epistemic_boundaries`、`limitations`、`limits` | 闭库边界声明（明确不宣称全局完备性、绝对新颖性或已完成前瞻实验） | `string` 或 `array[string]` |
| `report_path`、`*_path`、`*_file` | 对应真实已落盘交付文件路径（`frontier-trend-report.md` / `screening-matrix.csv` / `temporal-landscape-ledger.json`） | `string` |

无法从闭库语料推导的未知动态契约键，统一输出结构化 `not_determinable` 对象（含 `status`、`field`、`reason`、`closest_produced_fields`、`next_action`），严禁填 `null` 或臆造数值。

## 3. 原生 `status` 枚举保真与六阶 UTF-8 无损压紧

1. **合法正向状态保真**：校验器解析 `output_contract.status` 与 `task.md` 中声明的枚举（按 `answered > complete > completed > success > ok` 优先级）。正常可解闭库语料一律输出合法正向枚举，**严禁在正常完整运行中误发或降级为 `partial`**；语料局限统一记入 `uncertainty`。
2. **允许的合法空数组**：`errors`、`warnings`、`conflicts`、`contradictions`、`unit_mismatch_warnings`、`omissions` 在真实无项时允许保持 `[]`，而分析类核心契约键严禁留空。
3. **21,500 B 六阶渐进无损压紧**：依次执行（1）清理调试与重复别名键 $\to$（2）紧凑 JSON 分隔符 $\to$（3）压缩大批量记录矩阵至核心可复算列（保全 100% `N/N` 记录）$\to$（4）按上限修剪次级辅助数组 $\to$（5）渐进缩短非受保护长散文 $\to$（6）在词/标点边界无省略号截短超长引文（严格保持原文精确子串）。全程保护 `case_id`、`status` 与全部契约根键。
