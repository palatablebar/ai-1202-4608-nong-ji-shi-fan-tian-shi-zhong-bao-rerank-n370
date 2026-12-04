> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 农技示范田试种包重排（`seedpacket`）

面向**县域农技推广站站长**的纯 Python 3.11 标准库后端服务，围绕**春播试种农作物品种申领单**提供在线检索、目录暂存发布与回滚、禁售与窗口校验、双时点遥测兼容及回执审计能力，最终输出**兼顾抗逆品类覆盖与播期窗口的试种品种推荐单**。

## 核心特性

- **零第三方依赖**：全程仅使用 Python 3.11 标准库（`sqlite3`、`http.server.ThreadingHTTPServer`、`dataclasses`、`argparse`、`unittest`），无需联网装包。
- **持久化状态与版本传播**：内置 SQLite WAL 账本与原子 JSON 回执导出，维护 `lexicon`、`catalog`、`restriction`、`telemetry` 四维世代号。
- **双形态交互**：提供结构化 CLI 子命令与 JSON HTTP API，内置 `sample_data/baseline_seed.json` 与 `sample_data/dirty_scenario.json`。

## 模块结构

- **M1 `crop_normalizer`（作物品种名规整）**：统一地方俗名与审定编号并保留原始查询字符区间。
- **M2 `variety_books`（试种名录增量发布）**：隔离缺检疫号条目并执行带世代乐观锁的发布回滚。
- **M3 `quarantine_rules`（检疫禁播与播期窗控制）**：按半开播期窗与病害检疫区拦截不宜试种品种。
- **M4 `plot_recall`（性状倒排与农作区召回）**：结合抗逆性状倒排与积温农作适配执行秩融合召回。
- **M5 `soil_moisture_feed`（墒情观测双时点特征）**：读取双时点合规的田间墒情与发芽率观测并提供兜底。
- **M6 `seasonal_reranker`（科属配额与时效重排）**：通过防溢出校准与最大余额科属配额保证品类覆盖。
- **M7 `trial_manifest`（试种申领回执审计）**：签发绑定检疫与名录世代的试种单并拦截过期回读。
- **M8 `exploration`（推广站分层稳定分桶与新品探索护栏）**：按 `SHA-256(推广站 × 分流层)` 确定性分桶（同站同层多次申领同桶、换层另算），仅探索臂在护栏健康时给抗逆新品追加探索权重；护栏只认申领时点已到齐的 SRM/失败率观测，越界即熔断——清单照常出品种，只停新品加权并回退对照臂。

## 快速开始

```bash
# 1. 初始化数据并检查状态
PYTHONPATH=src python3 -m seedpacket init-db
PYTHONPATH=src python3 -m seedpacket status

# 2. 执行常规查询与脏数据退化演示
PYTHONPATH=src python3 -m seedpacket rerank-varieties --query "耐旱春玉米包 示范田" --at "2026-12-02T10:00:00Z"
# 3. 推广站 × 分流层稳定分桶，探索臂给抗逆新品加探索权重（响应含 exploration 与护栏摘要）
PYTHONPATH=src python3 -m seedpacket rerank-varieties --query "耐旱春玉米包 示范田" --at "2026-12-02T10:00:00Z" --station-id station-001 --layer layer_demo
# 晚于臂观测到达时间的申领：护栏越界熔断，清单照常返回，仅停止新品加权（experiment_arm 回退 control）
PYTHONPATH=src python3 -m seedpacket rerank-varieties --query "耐旱春玉米包 示范田" --at "2026-12-02T20:00:00Z"
PYTHONPATH=src python3 -m seedpacket demo-dirty

# 4. 启动 HTTP 服务（默认端口 18247）
PYTHONPATH=src python3 -m seedpacket serve --host 0.0.0.0 --port 18247
```

## 运行测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
pytest -q
```

## Docker Compose 部署

```bash
docker compose up -d --build
curl -s http://127.0.0.1:18247/healthz
```

更多契约与运维细节请参阅 `docs/SPEC.md`、`docs/DEPTH.md` 与 `docs/RUNBOOK.md`。
