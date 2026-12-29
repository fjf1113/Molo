# Molo Read-Only Memory MCP Server (`molo-memory`)

本地只读 Stdio MCP Server，将 M1 上 Molo 的结构化复盘、已确认待办、原始转写、人物画像与 Playbook 经验库安全暴露给本机 Antigravity 与 Codex CLI 按需检索。

## 安全与架构边界

- **严格只读**：SQLite 强制 URI `mode=ro` + `PRAGMA query_only=ON` + `PRAGMA busy_timeout=500` + 短 `BEGIN DEFERRED` 事务（兼容 WAL 并发，绝不修改主库 schema 或数据）。
- **零公网暴露**：仅使用本地 Stdio 进程通信，不开任何网络端口。
- **默认工作隔离与降噪**：
  - 默认 `scope="work"`（仅当用户明确要求生活/亲密关系时再传 `life`/`all`）；
  - `get_todos` 默认仅返回已确认同步进 Apple 提醒的 `synced` 待办；候选区需显式 `include_candidates=true` 且强制标注 `[未确认候选]`；
  - `query_playbook` 仅返回生效态（`work`/`social` `active`、`relationship` `approved`），排除已合并/待审批/已驳回卡片；
  - 全局过滤 `labels.private=1`、`context_marks.exclude_from_review=1`、`hide=1`、`low=1`、`conf<0.5`；
  - 第三方声纹得分低于门槛（默认 `0.48`）且未人工锁定的记录，默认不归入人物画像与人物检索，防路人误认污染。

## 独立环境安装（不污染主服务 `.venv`）

```bash
python3.12 -m venv ~/.molo/mcp-venv
~/.molo/mcp-venv/bin/pip install -r ~/Projects/Molo/mcp/requirements.txt
```

## 双端接入

- **Antigravity**：在 `~/.gemini/config/mcp_config.json` 注册 `molo`（Stdio 指向 `~/.molo/mcp-venv/bin/python ~/Projects/Molo/mcp/molo_mcp.py`）。
- **Codex CLI**：

```bash
codex mcp add molo -- ~/.molo/mcp-venv/bin/python ~/Projects/Molo/mcp/molo_mcp.py
```

## 运行测试

```bash
~/.molo/mcp-venv/bin/python -m unittest discover -s ~/Projects/Molo/mcp -p "test_*.py" -v
```
