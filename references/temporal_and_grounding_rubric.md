# 时间口径分层、小样本护栏、多准则代表作与循证空白规范

本手册规定 `frontier-evidence-compass` 的定量统计规则、小样本反误判护栏、多准则代表作权重、定量量纲一致性审计、GRADE 确定性封顶及三类认知边界硬分离标准。

## 1. PRISMA 流量守恒与七档日期口径敏感性

1. **镜像去重优先级（`DateCaliber`）**：
   - 同 DOI 或归一化标题相似度 `>= 0.92`（或同标题+同年）记录自动归并；
   - 保留优先级：`published_journal (0) > conference_proceedings (1) > online_first (2) > reported_year_unspecified_basis (3) > preprint (4) > working_memo (5) > missing_unverified (6)`；
   - 被归并镜像记入 `duplicate_of` 并标 `EC_DUPLICATE_MIRROR`，移出所有年度计数但绝不从纳排矩阵中删除。
2. **三条闭合守恒等式**：
   - `identified == duplicates + unique`
   - `unique == dated + undated`
   - `unique == included + excluded_non_duplicate + borderline_review`
3. **三口径日期敏感性检验（`date_basis_sensitivity`）**：
   - 并列输出（A）全量唯一有年份、（B）仅同行评议正式出版（`published_journal` + `conference_proceedings`）、（C）剔除预印本与在线优先三组峰值年与后半段占比，显式标出 `peak_shift_detected`，防止预印本扎堆或在线优先提前释放造成虚假拐点。
4. **空缺年份绝不插值**：跨度内零记录年份记入 `empty_gap_years`，严禁线性插值或补零外推。

## 2. 小样本非机械判别护栏（突发年与生命周期）

1. **突发年与拐点护栏**：
   - 仅当去重有年份总数 `n >= 8`、某年计数 `c_y >= 2` 且 `z_y = (c_y - mu) / sigma > 1.0` 时，方标为 `inflection_candidate_detected`；
   - 若 `n < 8` 或最大年计数 `<= 2`，强制标为 `small_sample_discrete_fluctuation`，禁止拟合参数化增长斜率或做未来预测。
2. **生命周期与反机械“衰退”护栏**：
   - 计算拉普拉斯平滑突现比 $E_t = \frac{(n_{\text{late}} + 0.5)/(N_{\text{late}} + 1)}{(n_{\text{early}} + 0.5)/(N_{\text{early}} + 1)}$；
   - `dormant`：年份跨度 `>= 4` 且末见年 `<= y_max - 3`；
   - `emerging`：首见年 `>= y_max - 2`、总提及 `>= 2` 且 `n_late > n_early`；
   - `growing`：`n_late >= 2` 且（`n_late >= 2 * max(1, n_early)` 或 `E_t >= 1.75`），**且**前半窗与后半窗各有 `>= 3` 条有年份记录；否则降级为 `insufficient_data`；
   - `declining`：`n_early >= 2` 且 `n_late >= 2` 且（`n_early >= 2 * n_late` 或 `1/E_t >= 1.75`），**且**两半窗记录数均 `>= 3`；小样本或平票**绝不机械标 `declining`**，而是输出 `insufficient_data` 或 `stable` 并写明离散波动依据。

## 3. 共现候选、术语漂移与定量量纲一致性审计

- **共现仅作候选**：仅后半段共现（`>= 2` 篇）标 `candidate_merge`，仅前半段共现（`>= 2` 篇）标 `candidate_split`，两段均有标 `persistent_cooccurrence`，统一附 `candidate_only_not_confirmed: true`。
- **术语漂移与同名异义**：对前后半段互斥词对计算上下文词 Jaccard，交叠 `>= 0.22` 且共享 `>= 3` 词时提示 `terminology_drift_candidate`（防止术语改名被误判为新主题）；对同一词跨文献上下文 Jaccard `< 0.08` 时提示 `homonymy_risk_candidate`。
- **定量端点量纲守恒**：自动巡检能量/功率（`Wh/mol`、`kWh/kg`、`pJ/MAC`、`mW/element`）、稳定性寿命（`T80`/`T90`/`cycles`/`hours`）、尺度面积（`cm2`/`mm2`/`nm`）、压力（`MPa`/`kPa`）与电导率（`mS/cm`/`S/cm`）。同族出现不可通约单位时写入 `unit_mismatch_warnings`，严禁跨文献直接数值相减或排序。

## 4. 四维多准则代表作遴选（拒绝唯被引排序）

每个时间阶段按公开权重综合评分并披露 `known_omissions`（无年份记录、坏损文件、单次长尾词与库外文献）：

| 评分维度 | 权重 | 判定信号与反偏倚作用 |
|---|---|---|
| `methodological_origin` | `0.40` | 首创构型、新范式起点或阶段内最早提出工作，保护长尾首创 |
| `pivotal_validation` | `0.30` | 含实测数值的基准验证、放大中试、户外/队列实证 |
| `counter_evidence_or_failure` | `0.15` | 明确揭示退化、结垢、溶解、失效边界或跨源反证的工作 |
| `in_batch_citation_capped` | `0.15` | 批内相对被引封顶至 15%；无被引数据时置 `0` 并标 `not_reported` |

## 5. GRADE 确定性封顶与三类边界硬分离

1. **GRADE 确定性四级制与主张强度封顶**：
   - 等级：`High` / `Moderate` / `Low` / `Very low`，按五项降级域（`risk_of_bias`、`inconsistency`、`indirectness`、`imprecision`、`publication_bias`）透明定级；
   - **主张措辞强度不得高于证据等级**：处于 `Low` / `Very low` 时禁用“确证因果”“显著拐点”“全面领先”等绝对化措辞。
2. **三类边界硬分离**：
   - **数据与方法不确定性（`uncertainty`）**：缺失年份、坏损/扫描 PDF、小样本波动、日期口径混杂、量纲不统一，严格区分 `reported` / `not_reported` / `not_applicable`；
   - **闭库未命中（`corpus_present_without_match`）**：`network=disabled` 下语料未收录某主题或某年份仅代表当前闭库覆盖边界，**绝不等同于全领域研究空白**；
   - **循证研究空白（`exclusion_evidenced_research_gap`）**：必须由语料内正向文本证据支撑（反复未决开放问题、方法尺度/工况失效、或跨独立源未决冲突），每条绑定 `search_scope`、`exclusion_evidence`、逐字原文短引、`batch_bounded=true` 与 `external_check_required=true`。
3. **跨源冲突缓和**：正反结论冲突时并列双方 `record_id + source_file + locator + verbatim_quote`，说明边界条件差异而不提前武断裁决。
