# 农技示范田试种包重排接口与数据契约规范

## 1. 服务定位

- **包名**：`seedpacket`
- **使用角色**：县域农技推广站站长
- **主业务对象**：春播试种农作物品种申领单
- **主业务结果**：兼顾抗逆品类覆盖与播期窗口的试种品种推荐单
- **核心指标字段**：`germination_rate`（标准单位 `ratio`，兼容辅助单位 `pct`，换算倍率 `0.01`）
- **业务分区字段**：`crop_family`

## 2. SQLite WAL 数据表清单

| 表名 | 角色 | 主键 / 唯一约束 |
| --- | --- | --- |
| `sed_edition_ledger` | 四维世代台账（lexicon/catalog/restriction/telemetry） | `PRIMARY KEY (sed_domain_slot)` |
| `sed_lexicon_rules` | 词典映射与生效时间窗规则 | `PRIMARY KEY (sed_rule_id)` |
| `sed_active_varieties` | 在线主目录记录 | `PRIMARY KEY (seed_id)` |
| `sed_staged_varieties` | 暂存待发布批次（坏行已隔离） | `PRIMARY KEY (sed_batch_id, seed_id)` |
| `sed_catalog_snapshots` | 历史目录世代全量快照 | `PRIMARY KEY (sed_generation)` |
| `sed_restriction_rules` | 禁售/停权独立约束表（不随目录回滚覆盖） | `PRIMARY KEY (seed_id, sed_win_start)` |
| `sed_telemetry_feed` | 双时点（采样/到达）遥测与实验观测流水 | 索引 `(seed_id, sed_sampled_at)` |
| `sed_issued_receipts` | 已签发回执与四维世代摘要台账 | `PRIMARY KEY (sed_receipt_id)` |
| `sed_runtime_state` | 授权凭据、Schema 版本与熔断开关状态 | `PRIMARY KEY (sed_state_key)` |

## 3. HTTP API 端点与状态码

- `GET /healthz` → `200 OK`：返回 WAL 模式、各表计数、四维世代与熔断状态。
- `GET /routes` → `200 OK`：返回全部已注册路由清单。
- `GET /api/v1/editions` → `200 OK`：返回当前四维世代号与有效 Schema。
- `GET|POST /api/v1/varieties` → `200 OK`：执行主查询，返回 `recommended_varieties`、词典解析、可见性决策、召回轨迹、遥测摘要、绑定世代的 `receipt`，以及 M8 探索决策 `experiment_arm` / `breaker_tripped` / `breaker_reason` / `exploration`。请求支持 `station_id`（推广站标识，缺省回退 `subject_id`）与 `layer`（分流层）；同一 `(station_id, layer)` 经 SHA-256 稳定映射到同一分桶与实验臂（`control`/`treatment`），换层独立计算。
- `POST /api/v1/lexicon` → `200 OK` / `400 Bad Request`：写入或更新词典规则并递增 `lexicon` 世代。
- `POST /api/v1/catalog/stage` → `200 OK`：校验待发布批次，合法行写入暂存表，非法行原样返回至 `rejected`。
- `POST /api/v1/catalog/publish` → `200 OK` / `409 Conflict`：校验 `expected_generation` 乐观锁后签发新世代。
- `POST /api/v1/catalog/restore` → `200 OK` / `409 Conflict`：按历史快照恢复主目录并继续递增目录世代号，保留独立禁售约束。
- `POST /api/v1/restrictions` / `POST /api/v1/grants` / `POST /api/v1/telemetry` → `200 OK`：分别推进 `restriction` / `telemetry` 世代。
- `GET /api/v1/receipts/<receipt_id>` → `200 OK`（有效） / `409 Conflict`（世代已漂移） / `404 Not Found`。
- `POST /api/v1/receipts/<receipt_id>/feedback` → `200 OK` / `409 Conflict`（陈旧回执拦截）。

## 4. CLI 子命令约定

- `python3 -m seedpacket init-db [--force]`：建表并幂等装载 `sample_data/baseline_seed.json`。
- `python3 -m seedpacket status`：打印当前数据库状态与四维世代。
- `python3 -m seedpacket rerank-varieties --query "..." [--at ...] [--zone ...] [--station-id ...] [--subject-id ...] [--layer ...]`：执行单次查询并输出结构化 JSON；`--station-id` 为推广站标识，与 `--layer` 共同决定稳定分桶。
- `python3 -m seedpacket demo-dirty`：一键演示脏查询退化、零结果轨迹与坏行隔离。
- `python3 -m seedpacket stage / publish / restore / verify-receipt / feedback`：直接从终端验证目录发布、回滚与回执防漂移。

## 5. M8 新品探索分桶与时点护栏契约

- **稳定分桶**：`bucket_index = int(SHA256("salt\x1flayer=<layer>|station=<station>")[:8], big) % bucket_count`（默认 100 桶、盐 `seedpacket-trial-exploration-v1`）；`bucket_index < round(treatment_share * bucket_count)`（默认 50）时为 `treatment` 臂，否则 `control`。无推广站标识的匿名请求固定 `control` 且不施加探索权重。哈希不使用进程内随机的内置 `hash()`，跨进程、跨时间一致。
- **探索加权**：仅当有效臂为 `treatment` 且熔断未打开时，对 `is_new=true` 的抗逆新品在精排 logit 上追加 `new_variety_boost`（默认 `0.35`），并启用 `sed_new_explore` 汉密尔顿配额桶保证新品曝光；条目输出 `assigned_arm` 与 `exploration_weight`，决策理由为 `SED_NEW_EXPLORATION_WEIGHTED`。
- **时点护栏**：护栏聚合 `sed_telemetry_feed` 中臂级 `exposures/failures`，且只计入 `sampled_at <= at` 与 `arrived_at <= at` 的观测；臂名兼容 `control/ctrl/对照` 与 `treatment/trt/experiment/explore/探索` 等别名。
- **越界判定（系统阈值，见 `configs/runtime.json#exploration.guardrail`）**：SRM 需总曝光 ≥ 20 且卡方统计量 ≥ 3.841（df=1，α=0.05）；处理臂失败率需曝光 ≥ 20 且 `failures/exposures > 0.20`。样本不足只观测不熔断，避免误杀小样本优质新品。
- **熔断效果**：查询时刻护栏越界（`telemetry.guardrail.breached=true`）或持久化开关 `sed_experiment_breaker` 打开时，响应 `breaker_tripped=true` 并给出原因；`experiment_arm` 与 `exploration.effective_arm` 回退 `control`，`weighting_enabled=false`、新品权重为 0；`recommended_varieties` 仍按基线重排正常输出，回执照常签发且保持世代一致。护栏为查询时点判定，读路径不写熔断世代，晚到记录不会影响更早 `at` 的申领。
