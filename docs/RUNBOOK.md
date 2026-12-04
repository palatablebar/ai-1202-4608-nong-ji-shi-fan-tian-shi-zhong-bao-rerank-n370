# 农技示范田试种包重排运行与验收手册

## 1. 本地直接运行（零装包）

```bash
PYTHONPATH=src python3 -m seedpacket init-db --force
PYTHONPATH=src python3 -m seedpacket status
PYTHONPATH=src python3 -m seedpacket rerank-varieties --query "耐旱春玉米包 示范田" --at "2026-12-02T10:00:00Z"
PYTHONPATH=src python3 -m seedpacket demo-dirty
```

## 2. 本地测试验证

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
pytest -q
```

## 3. 容器化启动与重启持久化检查

```bash
docker compose up -d --build
curl -s http://127.0.0.1:18247/healthz
curl -s http://127.0.0.1:18247/routes
docker compose restart
curl -s http://127.0.0.1:18247/api/v1/editions
docker compose down -v --remove-orphans
```

## 4. 常见问题排查

- **409 冲突（目录发布或回滚失败）**：先请求 `GET /api/v1/editions` 获取最新 `catalog` 世代号，再填入 `expected_generation`。
- **409 陈旧回执（反馈被拒）**：词典、目录、禁售约束或遥测读数之一发生过更新，需重新调用 `/api/v1/varieties` 获取新回执。
- **SQLite 路径覆盖**：通过环境变量 `SEEDPACKET_DB_PATH` 或命令行 `--db` 指定独立数据文件路径。
