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
- `GET|POST /api/v1/varieties` → `200 OK`：执行主查询，返回 `recommended_varieties`、词典解析、可见性决策、召回轨迹、遥测摘要及绑定世代的 `receipt`。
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
- `python3 -m seedpacket rerank-varieties --query "..." [--at ...] [--zone ...]`：执行单次查询并输出结构化 JSON。
- `python3 -m seedpacket demo-dirty`：一键演示脏查询退化、零结果轨迹与坏行隔离。
- `python3 -m seedpacket stage / publish / restore / verify-receipt / feedback`：直接从终端验证目录发布、回滚与回执防漂移。
