# 农技示范田试种包重排架构与工程深度登记

- **所属领域**：AI/ML — 搜索与推荐（精排重排与多样性-时效约束）
- **服务角色**：面向县域农技推广站站长，承接春播试种农作物品种申领单并输出兼顾抗逆品类覆盖与播期窗口的试种品种推荐单
- **运行依赖**：Python 3.11 纯标准库（零第三方依赖），持久化基于 SQLite WAL 与原子 JSON 导出
- **跨模块版本传播**：词典（lexicon）、目录（catalog）、限制/授权（restriction）、遥测（telemetry）四维世代号经 SQLite 台账单调推进，并在回执核验与反馈提交时严格校对

## 功能模块

| 编号 | 模块名称 | 职责摘要 | 核心文件 | 验证测试 |
| --- | --- | --- | --- | --- |
| M1 | 作物品种名规整 | 统一地方俗名与审定编号并保留原始查询字符区间。 | `src/seedpacket/crop_normalizer/contracts.py`, `src/seedpacket/crop_normalizer/agronomy_terms.py`, `src/seedpacket/crop_normalizer/service.py` | `tests/test_crop_normalizer.py` |
| M2 | 试种名录增量发布 | 隔离缺检疫号条目并执行带世代乐观锁的发布回滚。 | `src/seedpacket/variety_books/contracts.py`, `src/seedpacket/variety_books/seed_editions.py`, `src/seedpacket/variety_books/service.py` | `tests/test_variety_books.py` |
| M3 | 检疫禁播与播期窗控制 | 按半开播期窗与病害检疫区拦截不宜试种品种。 | `src/seedpacket/quarantine_rules/contracts.py`, `src/seedpacket/quarantine_rules/sowing_window.py`, `src/seedpacket/quarantine_rules/service.py` | `tests/test_quarantine_rules.py` |
| M4 | 性状倒排与农作区召回 | 结合抗逆性状倒排与积温农作适配执行秩融合召回。 | `src/seedpacket/plot_recall/contracts.py`, `src/seedpacket/plot_recall/trait_recall.py`, `src/seedpacket/plot_recall/service.py` | `tests/test_plot_recall.py` |
| M5 | 墒情观测双时点特征 | 读取双时点合规的田间墒情与发芽率观测并提供兜底。 | `src/seedpacket/soil_moisture_feed/contracts.py`, `src/seedpacket/soil_moisture_feed/field_sensors.py`, `src/seedpacket/soil_moisture_feed/service.py` | `tests/test_soil_moisture_feed.py` |
| M6 | 科属配额与时效重排 | 通过防溢出校准与最大余额科属配额保证品类覆盖。 | `src/seedpacket/seasonal_reranker/contracts.py`, `src/seedpacket/seasonal_reranker/quota_diversity.py`, `src/seedpacket/seasonal_reranker/service.py` | `tests/test_seasonal_reranker.py` |
| M7 | 试种申领回执审计 | 签发绑定检疫与名录世代的试种单并拦截过期回读。 | `src/seedpacket/trial_manifest/contracts.py`, `src/seedpacket/trial_manifest/seed_receipt.py`, `src/seedpacket/trial_manifest/service.py` | `tests/test_trial_manifest.py` |
| M8 | 推广站分层稳定分桶与新品探索护栏 | SHA-256 确定性分桶（同站同层同桶、换层另算），探索臂给抗逆新品加权重；时点 SRM/失败率护栏越界熔断，只停加权不停清单。 | `src/seedpacket/exploration/contracts.py`, `src/seedpacket/exploration/bucketing.py`, `src/seedpacket/exploration/decision.py`, `src/seedpacket/exploration/service.py`, `src/seedpacket/soil_moisture_feed/field_sensors.py` | `tests/test_exploration.py`, `tests/test_soil_moisture_feed.py` |

## 深度陷阱登记表

| 陷阱编号 | 业务边界与故障场景 | 处理位置 | 验证测试 |
| --- | --- | --- | --- |
| TRAP-19 | 禁售与授权有效窗口严格按左闭右开 [start, end) 判定，起止边界不误放也不误杀 | `src/seedpacket/quarantine_rules/sowing_window.py` | `tests/test_quarantine_rules.py::TestSeedBatchRestriction::test_half_open_window_boundary` |
| TRAP-23 | 目录发布与回滚校验预期世代号（乐观锁），冲突返回冲突异常，回滚时世代继续单调递增 | `src/seedpacket/variety_books/service.py` | `tests/test_variety_books.py::TestSeedBatchCatalog::test_optimistic_lock_and_monotonic_restore` |
| TRAP-24 | 重排阶段按区域份额与新品保底规则平衡排序，避免单一来源垄断前排曝光 | `src/seedpacket/seasonal_reranker/quota_diversity.py` | `tests/test_seasonal_reranker.py::TestSeedBatchRanker::test_quota_and_diversity_allocation` |
| TRAP-26 | 回执与审计快照经临时文件刷盘后原子替换写入，服务重启后可完整回读状态 | `src/seedpacket/trial_manifest/seed_receipt.py` | `tests/test_trial_manifest.py::TestSeedBatchAudit::test_atomic_receipt_export_and_reload` |
| TRAP-31 | 排序重排强制执行同区域上限约束，超出配额的候选项延后顺延或让位其他分区 | `src/seedpacket/seasonal_reranker/quota_diversity.py` | `tests/test_seasonal_reranker.py::TestSeedBatchRanker::test_diversity_zone_cap_enforced` |
| TRAP-35 | 回执绑定词典/目录/限制/遥测四维世代摘要，任一上游变更后沿用旧回执立即拦截 | `src/seedpacket/trial_manifest/service.py` | `tests/test_trial_manifest.py::TestSeedBatchAudit::test_stale_receipt_rejected_after_mutation` |
| TRAP-42 | 结合词条倒排与代码编码双路召回并采用倒数秩融合（RRF）生成稳定候选集 | `src/seedpacket/plot_recall/trait_recall.py` | `tests/test_plot_recall.py::TestSeedBatchRecall::test_dual_channel_rrf_fusion` |
| TRAP-43 | 禁售/停权规则独立于目录快照持久化，目录回滚至旧世代后不会复活已禁售项 | `src/seedpacket/quarantine_rules/service.py` | `tests/test_quarantine_rules.py::TestSeedBatchRestriction::test_restriction_survives_catalog_restore` |
| TRAP-44 | 基于历史展示位次应用逆倾向加权（IPS）消除高位偏置，并对新入库项施加冷启扶植 | `src/seedpacket/plot_recall/trait_recall.py` | `tests/test_plot_recall.py::TestSeedBatchRecall::test_ips_debias_and_new_item_boost` |
| TRAP-50 | 监测实验分组流量配比偏斜（SRM）及异常失败率，超阈值立即触发护栏告警与熔断 | `src/seedpacket/soil_moisture_feed/field_sensors.py` | `tests/test_soil_moisture_feed.py::TestSeedBatchTelemetry::test_srm_guardrail_breach_detection` |
| TRAP-53 | 上游词典、目录、禁售或遥测任一变更均推进对应世代位并向回执与审计模块实时传播 | `src/seedpacket/trial_manifest/service.py` | `tests/test_trial_manifest.py::TestSeedBatchAudit::test_edition_vector_propagation` |
| TRAP-54 | 脏查询、空白字符或过期凭据进入请求链时优雅退化并返回清晰可观测状态，不崩溃 | `src/seedpacket/crop_normalizer/service.py` | `tests/test_crop_normalizer.py::TestSeedBatchLexicon::test_dirty_query_graceful_degradation` |
| TRAP-55 | 同一推广站在同一分流层多次申领必须落入同一分桶；分桶使用 SHA-256 稳定哈希（非进程随机 `hash()`），层参与作用域，换层独立另算且跨进程一致 | `src/seedpacket/exploration/bucketing.py` | `tests/test_exploration.py::TestSeedBatchStableBucketing::test_same_station_layer_always_same_bucket` / `test_bucket_stable_across_processes` / `test_layer_switch_recomputes_independently` |
| TRAP-56 | 护栏只认申领时点已到齐的观测：`sampled_at <= at` 且 `arrived_at <= at` 才计入 SRM/失败率；采样早但到达晚的记录不能让更早申领提前熔断 | `src/seedpacket/soil_moisture_feed/field_sensors.py` | `tests/test_exploration.py::TestSeedBatchPointInTimeGuardrail::test_late_arriving_record_cannot_stop_early_claim` |
| TRAP-57 | SRM 卡方越界（样本总量达下限且 χ²≥3.841）或处理臂失败率越界（n≥20 且 rate>0.20）才熔断；触发后推荐清单照常产出，仅新品探索加权停止、有效臂回退 `control` | `src/seedpacket/exploration/decision.py`, `src/seedpacket/seasonal_reranker/service.py` | `tests/test_exploration.py::TestSeedBatchExplorationPipeline::test_late_guardrail_breach_stops_weight_but_keeps_list` |
| TRAP-58 | 阈值带最小样本门槛（SRM 20 / 失败率 20）与卡方显著性，小样本优质新品不因几次偶发失败被误杀；探索臂下新品进入 `sed_new_explore` 配额桶并在条目上回传 `exploration_weight` | `src/seedpacket/soil_moisture_feed/field_sensors.py`, `src/seedpacket/seasonal_reranker/quota_diversity.py` | `tests/test_exploration.py::TestSeedBatchPointInTimeGuardrail::test_small_sample_good_new_variety_not_killed` / `TestSeedBatchExplorationPipeline::test_treatment_station_weights_new_varieties` |
