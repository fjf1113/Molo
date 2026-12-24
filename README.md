<div align="center">

<img src="docs/media/logo.svg" width="92" alt="Molo Logo">

# Molo-MomentLog（默录）

**个人全链路 AI 记忆吊坠与双模型复盘系统 · 硬件 ¥100+ · 全本地运行 · 物理断电隐私**

<p>
  <a href="LICENSE"><img alt="License: Noncommercial" src="https://img.shields.io/badge/license-Noncommercial%20Only-1A1D29?style=flat-square"></a>
  <img alt="iPhone iOS 17+" src="https://img.shields.io/badge/iPhone-iOS%2017%2B-1A1D29?style=flat-square&logo=apple">
  <img alt="Server macOS Apple Silicon" src="https://img.shields.io/badge/Mac-Apple%20Silicon-1A1D29?style=flat-square&logo=apple">
  <img alt="Hardware XIAO nRF52840 Sense" src="https://img.shields.io/badge/hardware-XIAO%20nRF52840%20Sense-1A1D29?style=flat-square">
  <img alt="Hardware Cost" src="https://img.shields.io/badge/DIY%20Cost-%C2%A5100%2B-4F6EF7?style=flat-square">
</p>

[三形态吊坠](#一三形态模块化吊坠¥100-diy) · [全链路架构](#二全链路如何运作) · [核心功能](#三核心功能与亮点) · [快速部署](#四快速开始) · [致谢与许可](#五致谢与开源许可禁止商用)

<br>

<table>
  <tr>
    <td align="center" width="33%">
      <img src="hardware/3ways_petg/renders/mode1_lanyard.jpg" width="240" alt="Molo 挂绳形态"><br>
      <sub><b>形态一：颈挂绳</b> · 通勤与全天无感佩戴</sub>
    </td>
    <td align="center" width="33%">
      <img src="hardware/3ways_petg/renders/mode2_magnetic.jpg" width="240" alt="Molo 磁吸形态"><br>
      <sub><b>形态二：磁吸背板</b> · 秒吸衣领/桌面/工牌</sub>
    </td>
    <td align="center" width="33%">
      <img src="hardware/3ways_petg/renders/mode3_clip.jpg" width="240" alt="Molo 领夹形态"><br>
      <sub><b>形态三：快拆领夹</b> · 会议与户外稳固夹持</sub>
    </td>
  </tr>
</table>

</div>

---

**Molo-MomentLog（默录 = Moment + Log）** 是一套完全运行在你自己设备上的个人记忆与成长复盘系统：
胸前佩戴一枚总成本 **¥100+** 的 DIY 蓝牙录音吊坠，通过原生 iOS App 离线缓存与**一键打点**，回到家自动通过本地 `sherpa-onnx` 完成离线转写与**多说话人声纹区分**，再由本机双模型（Codex + Gemini）按工作 / 生活两段式复盘，自动将承诺待办写入 **Apple iCloud 提醒事项（次日 07:30）**，并将每日复盘与长期经验库沉淀为纯 Markdown 同步至 **iCloud Drive（兼容 Obsidian）**。

> [!IMPORTANT]
> **隐私原则：全本地 + 物理硬开关兜底**
> 所有原始音频、声纹、SQLite 数据库与复盘状态全部保存在你家 Mac 的仓外目录 `~/.molo/`，绝不上传第三方云端存储；吊坠侧边配备串联电池负极的物理拨动开关（一拨彻底断电停录）。**正因为全链路都在本地运行并由物理开关兜底，软件层不做私密时段的过滤或脱敏层**，确保本地个人记录完整可控。

---

## 一、三形态模块化吊坠（¥100+ DIY）

**核心硬件**：`Seeed Studio XIAO nRF52840 Sense` + `502030` 锂电池（带保护板）+ `SS12D00G3` 物理硬开关 + 自研三形态可换后盖 3D 打印外壳（[完整 3D 文件与装机说明见 hardware/](hardware/)）。

<p align="center">
  <img src="hardware/enclosure/stl/00_v3.0真实STL六视角渲染图.png" width="46%" alt="Molo 外壳六视角工程渲染">
  <img src="hardware/enclosure/stl/02_硬件入壳与正面外观.png" width="46%" alt="Molo 硬件内部排布与入壳视图">
</p>
<p align="center"><sub>左：三形态模块化主壳六视角结构；右：上部横放 502030 电池、下部偏置 XIAO 主板与侧边硬开关布局（电池区无螺丝、无磁铁挤压）。</sub></p>

### 物理开关安全接线
<p align="center">
  <img src="docs/media/wiring.svg" width="640" alt="只剪黑线串联 SS12D00G3 开关接线图">
</p>

> [!CAUTION]
> 电池焊接铁律：**红线保持完整不动，只剪断黑线串联开关**；上板焊接前务必用万用表确认 `BAT+` / `BAT−` 正负极性，严禁红黑裸线短接。

---

## 二、全链路如何运作

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/architecture-dark.svg">
    <img src="docs/media/architecture-light.svg" width="840" alt="Molo 全链路架构图：吊坠 -> iPhone App -> Mac 本地转写与双模型复盘 -> iCloud 提醒与知识沉淀">
  </picture>
</p>

1. **白天无感采集 + 一键打点**：吊坠经加密蓝牙发送 Opus 音频给 iPhone，App 离线落盘缓存；开会或关键聊天时在「设备」页点一下**「一键打点」**（0ms 轻震落盘 + 5 秒撤销窗口），事后在「今日」竖直时间轴里补全主题、地点或标记娱乐过滤。
2. **回家高吞吐本地转写**：手机连上家 Wi-Fi 后经异步解耦队列（`molo_ingest.py`）高速上传，十几小时积压录音几分钟清空；本地 `sherpa-onnx` 完成离线转写与**多说话人声纹识别**（区分本人、伴侣、直系领导、同事等）。
3. **两段式双模型复盘与行动闭环**：
   - **工作段（到家自动结算）** + **生活段 & 晚间补充（睡前结算）**，按时间/地点/手动场景标记切分并排除娱乐时段；
   - 复用本机订阅 CLI（Codex + Gemini）双视角交叉点评与故障自动切换，严控每日额度、**禁止付费按量 API 回退**；
   - 明确承诺的明日待办经原生 Swift EventKit CLI 写入 Apple 提醒事项（次日 `07:30` 响铃）；
   - 每日复盘、周/月报与长期经验库（工作 / 社交 / 亲密关系审批）同步纯 Markdown 到 iCloud Drive，并经脱敏 Bark 推送点击直达 App（`molo://review/YYYY-MM-DD`）。

---

## 三、核心功能与亮点

| 模块 | 核心能力 | 源码路径 |
|---|---|---|
| **iOS 原生 App** | 3 形态 3D 吊坠切换与拆解、极简一键打点、时间轴内联标记编辑/删除、对话内一键声纹认领、近 3 天+月历复盘中心、设置页多说话人画像管理（支持免费 Apple ID / SideStore 自签） | [app/ios/](app/ios/) |
| **Mac 本地服务端** | 高吞吐异步收包队列、防重放设备绑定鉴权、`/admin` 网页数据与复盘控制台 | [server/](server/) |
| **本地离线 ASR** | Qwen3-ASR + SenseVoice + Silero VAD + 3D-Speaker 多人声纹引擎 | [asr/](asr/) |
| **双模型复盘引擎** | 工作/生活两段式调度、分层去截断、Codex/Gemini 故障转移、EventKit 提醒、Playbook 审批与周/月报 | [review/](review/) |
| **固件与 3D 硬件** | C+ 隐蔽低功耗呼吸灯固件、挂绳/磁吸/领夹三形态 PETG 打印件 | [firmware/](firmware/) · [hardware/](hardware/) |

---

## 四、快速开始

### 1. 准备 Mac 环境与仓外私有目录（`~/.molo/`）
所有个人数据与密钥均放在仓库外的 `~/.molo/`（绝不进入 Git）：
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./scripts/models.sh

mkdir -p ~/.molo/data ~/.molo/review/state ~/.molo/review/output ~/.molo/bin
cp review/config.example.json ~/.molo/review/config.json
# 编辑 ~/.molo/review/config.json 填入你自己的 token、坐标与 Bark Key（选填）
swiftc -O review/molo_ek_reminders.swift -o ~/.molo/bin/molo_ek_reminders
```

### 2. 启动后台服务与手机扫码配对
```bash
chmod +x review/molo_ctl.sh
./review/molo_ctl.sh start
./review/molo_ctl.sh status

# 生成配对二维码（iPhone 相机扫码，点「在 Molo 中打开」即可自动完成设备绑定）
.venv/bin/python server/molo_server.py pair
```
> 家庭局域网内可使用默认局域网地址；如需外出远程传音频或看复盘，推荐使用 **Tailscale** 或 **HTTPS 反向代理** 加密传输，切勿将 HTTP 明文端口暴露到公网。

### 3. 编译并安装 iOS App（`Molo.ipa`）
- **云端免 Xcode 编译（推荐）**：直接将本仓库接入 **Codemagic**（自动识别根目录 [codemagic.yaml](codemagic.yaml)，免费 M2 Mac 云编译产出 `Molo.ipa`），再通过 SideStore 自签装到 iPhone；若使用 GitHub Actions，可将 [docs/github-workflows/build-ipa.yml](docs/github-workflows/build-ipa.yml) 复制到 `.github/workflows/build-ipa.yml` 手动触发。
- **本机 Xcode 编译**：进入 `app/ios/` 运行 `./configure.sh --no-health`。

---

## 五、致谢与开源许可（禁止商用）

### 致谢
- **核心启发与软件底座**：特别感谢开源项目 **余音（[leemingynng-create/yuyin](https://github.com/leemingynng-create/yuyin)）** 带来的启发，让我决定在此基础上复刻并深度二次开发出 Molo-MomentLog 的整套双模型复盘、一键打点、时间轴标记、多说话人画像与自动化提醒体系。
- **硬件与外壳启发**：特别感谢开源项目 **[JeffreyJiaruiYang/teletine](https://github.com/JeffreyJiaruiYang/teletine)** 在外壳形态、模块化佩戴与物理开关人机工程上的设计启发。
- **底层固件与开源组件**：感谢 [BasedHardware/omi](https://github.com/BasedHardware/omi)、`sherpa-onnx`、`Three.js` 等优秀开源项目（完整清单见 [NOTICE.md](NOTICE.md)）。

### 开源许可（禁止商用）
本项目参考 `teletine` 的非商用许可模式，**仅限个人学习、DIY 自用与非商业开源交流，禁止任何形式的商业用途（包括但不限于售卖成品硬件、收费云服务或商业二次分发）**：
- **本项目原创与二次开发部分**：采用 **PolyForm Noncommercial License 1.0.0**（详见 [LICENSE](LICENSE)）；
- **硬件与 3D 结构文件（`hardware/`）**：采用 **CC BY-NC 4.0（署名-非商业性使用 4.0）**；
- **上游引用的第三方开源组件**：各自保留其原有开源协议与版权声明（详见 [NOTICE.md](NOTICE.md)）。
