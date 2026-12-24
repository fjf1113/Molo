# Molo-MomentLog（默录）：个人全链路 AI 记忆吊坠与双模型复盘系统

> **Molo = Moment + Log**：一套总硬件成本 **¥100+** 的个人 DIY 蓝牙录音吊坠 + 原生 iOS 伴侣 App + Mac 本地离线语音转写与多说话人声纹 + 双模型（Codex / Gemini）两段式复盘 + Apple iCloud 提醒事项 + Markdown 长期经验库。

---

## 项目简介

Molo-MomentLog（默录）是一套完全运行在你自己设备上的**个人记忆与成长复盘系统**：

1. **白天无感佩戴记录**：胸前佩戴仅百元出头 DIY 的超轻蓝牙录音吊坠，通过蓝牙把音频缓存进 iPhone；遇到重要会议、聊天或灵感，在 App「设备」页点一下**「一键打点」**记下时间戳，开完会后再去「今日」时间轴补全主题与地点。
2. **回家自动本地转写**：回到家连上 Wi-Fi，iPhone 通过异步高吞吐队列把全天录音快速传给家里的 Mac，由本地 `sherpa-onnx` 完成离线语音转写与**多说话人声纹区分**（区分你、伴侣、领导、同事等）。
3. **两段式双模型复盘与行动闭环**：
   - **工作段（到家自动结算）** + **生活段 & 晚间补充（睡前结算）**，结合时间、地点与你手动打的场景标记自动切分，一键排除娱乐/刷视频时段省额度；
   - 复用本机订阅 CLI（Codex + Gemini）双视角交叉复盘，严控每日额度、**绝不回退付费按量 API**；
   - 明确承诺的明日待办自动写入 **Apple iCloud 提醒事项（次日 07:30 响铃）**；
   - 每日复盘、周/月报与长期经验库（工作 / 社交 / 亲密关系审批）全部同步纯 Markdown 到 **iCloud Drive**（无缝兼容 Obsidian），并支持 Bark 脱敏推送直达 App 复盘页。

---

## 隐私原则：全本地 + 物理硬开关兜底

- **全链路本地运行**：所有原始录音、转写文本、声纹、SQLite 数据库与复盘状态全部存在你自己 Mac 的仓外目录 `~/.molo/`，**不上传任何第三方云端存储**。
- **不做软件私密时段过滤**：因为整个系统全部运行在本地，且吊坠侧边配备了串联电池负极的 **`SS12D00G3` 物理硬开关**（一拨彻底断电停录），隐私完全由物理硬件开关兜底，**因此软件层不做私密时段过滤或额外脱敏层**，保证本地记录完整可控。

---

## 仓库目录说明

| 目录 / 文件 | 说明 |
|---|---|
| `app/ios/` | iOS SwiftUI 客户端（`Molo.xcodeproj` → `Molo.ipa`，支持免费 Apple ID / SideStore 自签） |
| `server/` | Mac 本地后端服务（高吞吐异步收包、多说话人声纹接口、复盘 API 与 `/admin` 网页控制台） |
| `asr/` | 本地离线语音识别与声纹服务（`sherpa-onnx`：Qwen3-ASR + SenseVoice + Silero VAD + 3D-Speaker） |
| `review/` | 两段式双模型复盘引擎、Swift 原生 EventKit 提醒 CLI、Bark 推送与 `launchd` 管理脚本 |
| `firmware/` | `XIAO nRF52840 Sense` 吊坠蓝牙录音与隐蔽呼吸灯固件源码及预编译包 |
| `hardware/` | 三形态模块化外壳 3D 打印文件（挂绳 / 磁吸 / 领夹可换后盖）与装机说明 |
| `scripts/` & `tools/` | 离线模型下载脚本、隐私扫描与调试工具 |
| `codemagic.yaml` | Codemagic 免费 M2 Mac 云编译配置（直接产出无签名 `Molo.ipa`） |
| `docs/github-workflows/` | GitHub Actions 构建模板（如需使用 Actions，复制到 `.github/workflows/` 即可） |

---

## 核心硬件与成本（¥100+）

- **主控**：`Seeed Studio XIAO nRF52840 Sense`（板载 PDM 麦克风 + IMU + 低功耗蓝牙）
- **电池**：`502030` 软包锂电池（上部横放，电池区无螺丝、无磁铁直接挤压）
- **隐私硬开关**：`SS12D00G3` 侧边物理拨动开关（串联黑线/负极）
- **外壳**：3D 打印三形态模块化后盖（挂绳 / 磁吸 / 领夹自由切换，文件见 [hardware/](hardware/)）

---

## 快速开始

### 1. Mac 本地环境与私有数据目录
所有私有配置与数据统一存放于仓库外的 `~/.molo/`：
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./scripts/models.sh

mkdir -p ~/.molo/data ~/.molo/review/state ~/.molo/review/output ~/.molo/bin
cp review/config.example.json ~/.molo/review/config.json
# 编辑 ~/.molo/review/config.json 填入你自己的 token、坐标与 Bark Key（选填）
swiftc -O review/molo_ek_reminders.swift -o ~/.molo/bin/molo_ek_reminders
```

### 2. 启动后台服务与手机配对
```bash
chmod +x review/molo_ctl.sh
./review/molo_ctl.sh start
./review/molo_ctl.sh status

# 生成配对二维码（iPhone 相机扫码，在 Molo 中打开即可自动完成绑定）
.venv/bin/python server/molo_server.py pair
```
> 家庭局域网内可直接使用默认局域网地址；如需在外远程传输录音或访问复盘，推荐搭配 **Tailscale** 或 **HTTPS 反向代理**，切勿将明文 HTTP 直接暴露至公网。

### 3. 编译并安装 iOS App
- **云端无签名编译（推荐，无需本机装 Xcode）**：直接使用 Codemagic（自动读取根目录 `codemagic.yaml`）产出 `Molo.ipa` 后用 SideStore 自签安装；如需使用 GitHub Actions，将 `docs/github-workflows/build-ipa.yml` 复制到 `.github/workflows/build-ipa.yml` 即可。
- **本机 Xcode 编译**：进入 `app/ios/` 运行 `./configure.sh --no-health`。

---

## 致谢

- **核心灵感与软件底座**：特别感谢开源项目 **余音（[leemingynng-create/yuyin](https://github.com/leemingynng-create/yuyin)）** 带来的启发，让我决定在此基础上复刻并深度二次开发出 Molo-MomentLog 的整套双模型复盘、快捷打点、多说话人画像与自动化提醒体系。
- **硬件与外壳灵感**：特别感谢开源项目 **[JeffreyJiaruiYang/teletine](https://github.com/JeffreyJiaruiYang/teletine)** 在外壳形态、佩戴方式与物理开关人机工程上的设计启发。
- **底层固件与开源组件**：感谢 [BasedHardware/omi](https://github.com/BasedHardware/omi)、`sherpa-onnx`、`Three.js` 等优秀开源项目（完整清单见 [NOTICE.md](NOTICE.md)）。

---

## 开源许可（禁止商用）

本项目参考 `teletine` 的非商用许可模式，**仅限个人学习、DIY 自用与非商业开源交流，禁止任何形式的商业用途（包括但不限于商业售卖成品、收费服务或商业二次分发）**：

- **本项目原创与二次开发部分**：采用 **PolyForm Noncommercial License 1.0.0**（详见 [LICENSE](LICENSE)）；
- **硬件与 3D 结构文件（`hardware/`）**：采用 **CC BY-NC 4.0（署名-非商业性使用 4.0）**；
- **上游引用的第三方开源组件**：各自保留其原有开源协议与版权声明（详见 [NOTICE.md](NOTICE.md)）。
