# Molo Read-Only Memory MCP Server (`molo-memory`)

本地只读 Stdio MCP Server，将主节点上 Molo 的结构化复盘、已确认待办、原始转写、人物画像与 Playbook 经验库安全暴露给 Antigravity 与 Codex 按需检索。

## 安全与架构边界

- **严格只读**：SQLite 强制 URI `mode=ro` + `PRAGMA query_only=ON` + `PRAGMA busy_timeout=500` + 短 `BEGIN DEFERRED` 事务（兼容 WAL 并发，绝不修改主库 schema 或数据）。
- **零公网暴露**：仅使用本地 Stdio 进程通信，不开任何网络端口。
- **默认工作隔离与降噪**：
  - 默认 `scope="work"`（仅当用户明确要求生活/亲密关系时再传 `life`/`all`）；
  - 远程工位入口可通过 `MOLO_FORCE_SCOPE=work` 服务端硬锁，拒绝 `life`/`all` 及情感/亲密关系查询（仅允许工作域与工作来源的 `social` 经验查询）；
  - `get_todos` 默认仅返回已确认同步进 Apple 提醒的 `synced` 待办；候选区需显式 `include_candidates=true` 且强制标注 `[未确认候选]`；
  - `query_playbook` 仅返回生效态（`work`/`social` `active`、`relationship` `approved`），排除已合并/待审批/已驳回卡片，并追溯合并子卡隐私标记；
  - 全局过滤 `labels.private=1`、`context_marks.exclude_from_review=1`（含事后局部私密标签拦截；注：事后新增局部排除标记对历史复盘摘要的拦截待进一步加固）、`hide=1`、`low=1`、`conf<0.5`（实时转写另有 `0.7` 质量门槛）；
  - 第三方声纹得分低于门槛（默认 `0.48`）且未人工锁定的记录，默认不归入人物画像与人物检索，防路人误认污染。

## 独立环境安装（不污染主服务 `.venv`）

```bash
python3.12 -m venv ~/.molo/mcp-venv
~/.molo/mcp-venv/bin/pip install -r ~/Projects/Molo/mcp/requirements.txt
```

## 本机双端接入

- **Antigravity**：在 `~/.gemini/config/mcp_config.json` 注册 `molo`（Stdio 指向 `~/.molo/mcp-venv/bin/python ~/Projects/Molo/mcp/molo_mcp.py`）。
- **Codex CLI**：

```bash
codex mcp add molo -- ~/.molo/mcp-venv/bin/python ~/Projects/Molo/mcp/molo_mcp.py
```

## 跨机远程只读接入（Tailscale + 受限 OpenSSH）

如需从另一台同 Tailnet 设备（例如工位电脑）安全调用主节点上的只读工作记忆：

1. 主节点保持 **Tailscale SSH 关闭**，仅开启系统 OpenSSH（无需开启「完全磁盘访问权限」），不在路由器开放公网端口。
2. 客户端生成专用 Ed25519 密钥对，将公钥写入主节点 `~/.ssh/authorized_keys` 并绑定来源 IP、禁用 Shell 与转发、强制执行工作域硬锁脚本：

```text
from="<CLIENT_TAILSCALE_IP>",restrict,command="<MOLO_REPO>/mcp/run_molo_mcp_work.sh" ssh-ed25519 <CLIENT_PUBLIC_KEY> work-molo-mcp
```

3. 客户端 MCP 配置指向 `ssh -T -i <PRIVATE_KEY_PATH> -o BatchMode=yes -o ServerAliveInterval=30 -o ConnectTimeout=10 <MAC_USER>@<MAC_TAILSCALE_IP>` 即可（首次连接需先手动执行一次 `ssh -T` 核验并信任主节点指纹）。

## 运行测试

```bash
~/.molo/mcp-venv/bin/python -m unittest discover -s ~/Projects/Molo/mcp -p "test_*.py" -v
```
