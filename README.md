<div align="center">

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/logo-dark.png">
  <img src="docs/media/logo-light.png" width="104" alt="Molo App Icon">
</picture>

<br><br>

# Molo-MomentLog（默录）

### 个人全链路 AI 记忆吊坠与双模型复盘系统

<p>
  <sub>硬件成本 ¥100+ &nbsp;·&nbsp; 全本地离线计算 &nbsp;·&nbsp; 物理硬开关断电隐私 &nbsp;·&nbsp; 零付费 API 回退</sub>
</p>

<p>
  <a href="LICENSE"><img alt="Noncommercial License" src="https://img.shields.io/badge/License-Noncommercial_Only-11151E?style=for-the-badge"></a>
  <img alt="iOS 17+" src="https://img.shields.io/badge/iOS-17%2B_Native_SwiftUI-11151E?style=for-the-badge&logo=apple&logoColor=white">
  <img alt="Apple Silicon" src="https://img.shields.io/badge/Mac-Apple_Silicon-11151E?style=for-the-badge&logo=apple&logoColor=white">
  <img alt="DIY Cost" src="https://img.shields.io/badge/DIY_Hardware-%C2%A5100%2B-3B5BDB?style=for-the-badge">
</p>

<p>
  <a href="#hardware">三形态吊坠</a> &nbsp;/&nbsp;
  <a href="#architecture">全链路架构</a> &nbsp;/&nbsp;
  <a href="#capabilities">核心能力</a> &nbsp;/&nbsp;
  <a href="#quickstart">部署指南</a> &nbsp;/&nbsp;
  <a href="#credits">致谢与许可</a>
</p>

<br>

<table>
  <tr>
    <td align="center" width="33.3%">
      <img src="hardware/3ways_petg/renders/mode1_lanyard.jpg" width="100%" alt="Molo 颈挂绳形态"><br>
      <sub><b>01 · 颈挂绳</b> — 通勤与全天无感佩戴</sub>
    </td>
    <td align="center" width="33.3%">
      <img src="hardware/3ways_petg/renders/mode2_magnetic.jpg" width="100%" alt="Molo 磁吸形态"><br>
      <sub><b>02 · 磁吸背板</b> — 秒吸衣领、桌面与工牌</sub>
    </td>
    <td align="center" width="33.3%">
      <img src="hardware/3ways_petg/renders/mode3_clip.jpg" width="100%" alt="Molo 领夹形态"><br>
      <sub><b>03 · 快拆领夹</b> — 会议与户外稳固夹持</sub>
    </td>
  </tr>
</table>

</div>

<br>

**Molo-MomentLog（默录 = Moment + Log）** 是一套完全运行在个人设备上的「可穿戴采集 → 离线转写 → 多说话人声纹 → 双模型复盘 → 提醒与知识沉淀」闭环系统。

白天佩戴一枚 **¥100+ DIY** 的模块化录音吊坠，通过原生 iOS App（支持白天 / 暗黑 / 色调三套自适应图标）离线缓存并在关键时刻**一键打点**；回到家后音频经局域网高速异步落盘至 Mac 本地，由 `sherpa-onnx` 离线转写并识别本人、伴侣、领导或同事声纹，再调度本机订阅的 **Codex + Gemini 双模型** 分段生成工作与生活复盘，自动把承诺待办写入 **Apple 提醒事项（次日 07:30）**，同时沉淀为纯 Markdown 同步至 **iCloud Drive（原生兼容 Obsidian）**。

> [!IMPORTANT]
> **隐私设计：全本地计算 + 物理硬开关兜底**
> 所有原始音频、声纹模型、SQLite 数据库与复盘记录均存储在你家 Mac 的仓外私有目录 `~/.molo/`，音频不出家门；吊坠侧边串联电池负极配备机械硬开关，拨断即彻底物理断电停录。**正因为全链路本地化且由硬件开关物理兜底，软件层刻意不做私密时段过滤或二次脱敏拦截**，让个人记录保持完整与可控。

---

<a id="architecture"></a>

## 全链路架构

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/architecture-dark.png">
    <img src="docs/media/architecture-light.png" width="100%" alt="Molo 全本地个人 AI 记忆与双模型复盘全链路架构图">
  </picture>
</p>

| 阶段 | 发生了什么 | 关键工程设计 |
| :--- | :--- | :--- |
| **01 · 采集** | 吊坠持续录制 `16kHz Opus` 音频并经加密 BLE 发往手机 | C+ 隐蔽低功耗呼吸灯固件；侧边 `SS12D00G3` 机械硬开关直断电池负极 |
| **02 · 缓存** | iPhone 离线落盘分段缓存；白天支持在「设备」页**一键打点** | 严格等 Mac 落盘 ACK 后再删除本地切片；「今日」竖直时间轴原地编辑/删除标记 |
| **03 · 计算** | 回家接入 Wi-Fi 自动触发高吞吐异步收包、离线转写与多人声纹 | `molo_ingest` 解耦转写防积压；工作（到家）/ 生活（睡前）双段式调度；双模型故障自动互备 |
| **04 · 闭环** | 行动项进入系统提醒，复盘与经验库沉淀为个人长期知识资产 | 原生 Swift EventKit CLI 写入次日 `07:30` 提醒；iCloud Markdown 镜像；Bark `molo://` 直达总结页 |

---

<a id="hardware"></a>

## 三形态模块化硬件（¥100+ DIY）

核心 BOM：`Seeed Studio XIAO nRF52840 Sense` + `502030` 3.7V 锂电池（带保护板）+ `SS12D00G3` 拨动开关 + 自研 PETG 三形态可换后盖 3D 打印外壳（完整 STL / 3MF 与装机参数见 [`hardware/`](hardware/)）。

<p align="center">
  <img src="hardware/enclosure/stl/00_v3.0真实STL六视角渲染图.png" width="48%" alt="Molo 外壳六视角工程渲染">
  &nbsp;
  <img src="hardware/enclosure/stl/02_硬件入壳与正面外观.png" width="48%" alt="Molo 内部器件排布">
</p>
<p align="center"><sub>上部横放 502030 电池、下部偏置 XIAO 主板与侧边物理硬开关；电池区严禁布置螺丝，磁吸件与软包电池物理隔离。</sub></p>

### 物理硬开关安全接线

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/wiring-dark.png">
    <img src="docs/media/wiring-light.png" width="100%" alt="物理硬开关安全接线示意：红线直连 BAT+，只剪黑线串联 SS12D00G3 开关">
  </picture>
</p>

> [!CAUTION]
> 电池焊接安全铁律：**红线保持完整直连 `BAT+`，只剪断黑线串联 `SS12D00G3` 开关**；上板前必须使用万用表实测正负极性，烙铁单次停留焊盘不超过 2 秒。

---

<a id="capabilities"></a>

## 仓库结构与核心能力

| 目录 | 模块 | 核心能力 |
| :--- | :--- | :--- |
| [`app/ios/`](app/ios/) | **原生 iOS App** | 3 形态 3D 吊坠切换与长按拆解、设备页一键打点（0ms 落盘 + 5s 撤销）、时间轴内联标记编辑/删除、对话内声纹认领、近 3 天 + 月历复盘视图、设置页多说话人画像管理、白天/暗黑/色调三套自适应图标 |
| [`server/`](server/) | **Mac 本地服务** | 异步高吞吐收包队列（`molo_ingest.py`）、一次性扫码自动设备绑定鉴权、`/admin` 网页控制台与复盘审批中心 |
| [`asr/`](asr/) | **离线语音引擎** | `Qwen3-ASR` + `SenseVoice` + `Silero VAD` + `3D-Speaker` 多人声纹识别（Apple Silicon 全离线） |
| [`review/`](review/) | **双模型复盘引擎** | 工作/生活两段式调度、分层去截断、Codex + Gemini 双视角故障互备（禁止付费 API 回退）、Swift EventKit 提醒写入、Playbook 经验审批与周/月报汇总 |
| [`firmware/`](firmware/) | **吊坠固件** | 基于 Zephyr / Nordic 的 `C+` 低功耗隐蔽呼吸灯固件与云端编译脚本 |
| [`hardware/`](hardware/) | **3D 结构外壳** | 挂绳 / 磁吸 / 领夹三形态模块化 PETG 打印件、工程渲染与组装说明 |

---

<a id="quickstart"></a>

## 快速开始

### 1. 初始化 Mac 本地环境与仓外私有目录（`~/.molo/`）

所有个人录音、声纹、令牌与配置均存放在仓库外的 `~/.molo/`，绝不进入 Git：

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./scripts/models.sh

mkdir -p ~/.molo/data ~/.molo/review/state ~/.molo/review/output ~/.molo/bin
cp review/config.example.json ~/.molo/review/config.json
# 编辑 ~/.molo/review/config.json，填入你自己的 token、坐标与 Bark Key（选填）
swiftc -O review/molo_ek_reminders.swift -o ~/.molo/bin/molo_ek_reminders
```

### 2. 启动常驻服务并扫码配对 iPhone

```bash
chmod +x review/molo_ctl.sh
./review/molo_ctl.sh start
./review/molo_ctl.sh status

# 生成一次性配对二维码（iPhone 相机扫码 -> 在 Molo 中打开，自动完成设备绑定）
.venv/bin/python server/molo_server.py pair
```

> 局域网默认直连即可使用；如需外出远程传音频或查看复盘，建议搭配 **Tailscale** 或 **HTTPS 反向代理**，切勿将 HTTP 端口直接暴露到公网。

### 3. 云端免 Xcode 编译并安装 `Molo.ipa`

- **Codemagic（推荐，免费 M2 Mac 云编译）**：导入本仓库后自动识别根目录 [`codemagic.yaml`](codemagic.yaml)，一键编译产出未签名 `Molo.ipa`，通过 **SideStore** 使用免费 Apple ID 自签安装至 iPhone。
- **GitHub Actions**：将 [`docs/github-workflows/build-ipa.yml`](docs/github-workflows/build-ipa.yml) 复制到 `.github/workflows/build-ipa.yml` 后手动触发。
- **本机 Xcode**：进入 `app/ios/` 运行 `./configure.sh --no-health`。

---

<a id="credits"></a>

## 致谢与开源许可（禁止商用）

### 致谢

- **核心启发与软件底座**：衷心感谢开源项目 **余音（[leemingynng-create/yuyin](https://github.com/leemingynng-create/yuyin)）** 带来的启发，促使我复刻并深度重构出 Molo-MomentLog 的双模型复盘引擎、异步收包、一键打点、时间轴标记、多说话人画像与自动化提醒闭环。
- **硬件形态启发**：衷心感谢开源项目 **[JeffreyJiaruiYang/teletine](https://github.com/JeffreyJiaruiYang/teletine)** 在三形态模块化外壳与硬件物理开关人机设计上的灵感启发。
- **底层开源生态**：感谢 [BasedHardware/omi](https://github.com/BasedHardware/omi)、`sherpa-onnx`、`Three.js` 等优秀项目（完整上游版权与许可声明见 [`NOTICE.md`](NOTICE.md)）。

### 开源许可（Noncommercial Only）

本项目参考 `teletine` 的非商业开源模式，**仅限个人学习、DIY 自用与非商业社区交流，严禁任何形式的商业用途（包括但不限于硬件成品售卖、收费云托管或商业二次分发）**：

- **原创与二次开发代码**：采用 **PolyForm Noncommercial License 1.0.0**（详见 [`LICENSE`](LICENSE)）；
- **硬件与 3D 打印文件（`hardware/`）**：采用 **CC BY-NC 4.0（署名-非商业性使用 4.0）**；
- **引用的第三方上游开源组件**：完整保留其原有协议与版权声明（详见 [`NOTICE.md`](NOTICE.md)）。
