# AGENTS.md — Molo（默录）项目协作规范

## 核心原则

1. **架构边界**：
   - 硬件固定走「三形态模块化外壳（`XIAO nRF52840 Sense` + `502030` 电池 + `SS12D00G3` 物理硬开关 + 可换挂绳/磁吸/领夹后盖）」。
   - 隐私以硬件物理开关兜底（拨至 `OFF` 且拔除 USB-C 方彻底断电）；软件端持续按 `labels.private=1` 与 `context_marks.exclude_from_review=1` 过滤；所有个人数据存储在仓外 `~/.molo/`，绝不提交进 Git。
   - 复盘与提醒计算留在 Mac 服务端执行，复用本机订阅 CLI（Codex / Antigravity），禁止配置付费按量 API 自动回退。
2. **安全红线**：
   - 涉及电池焊接/接线，必须先剪断黑线再接开关，上板前万用表测正极性。
   - 严禁将 `.env`、`config.json`、真实配对 `token`、Bark key、个人录音或真实经纬度提交到仓库。
3. **开源与许可边界**：
   - 本项目原创代码、修改部分与集成版本基于 `PolyForm Noncommercial License 1.0.0`，`hardware/` 下的 3D 外壳设计文件遵循 `CC BY-NC 4.0`（均限非商业用途，允许按许可条款修改与分享，禁止商用；上游组件保留其各自原有许可协议与版权声明，详见 `LICENSE` 与 `NOTICE.md`）。
4. **Codex 协作核验规范**：
   - 凡是涉及代码改动，交付前用本机 Codex CLI `gpt-6.3-astra`（`--effort high`）做一轮实打实的校验核实（只修编译错误、真实 bug 与数据/并发隐患，不陷入反复套娃）。
   - 凡是涉及需求梳理、产品方案或架构权衡，可调用本机 Codex CLI `gpt-6.3-astra`（`--effort medium`）补充第二视角意见，帮助对齐需求边界。
5. **版本与 GitHub Tag 发布规范**：
   - 每次交付功能或修复改动推送到 GitHub 时，必须同步递增三段式版本号（`X.Y.Z`，满 9 进位：`1.1.0` → `1.1.1` … `1.1.9` → `1.2.0`，`CFBundleVersion` 同步递增如 `110` → `111` … `120`），同时更新 `app/ios/project.yml`、`server/molo_server.py` 与 `app/ios/Molo/DemoV5.swift` 三处。
   - 提交信息以版本号开头（如 `v1.1.1: ...`），并打对应的附注 Git Tag（`git tag -a vX.Y.Z -m "..."`）一并推送到 `origin`，便于在 GitHub Tags/Releases 中清晰追踪每版改动与一键回滚。
