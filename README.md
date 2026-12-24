<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/logo-dark.png">
  <img src="docs/media/logo-light.png" width="88" alt="Molo">
</picture>

# Molo-MomentLog（默录）

**个人全链路 AI 记忆吊坠与双模型复盘系统** · 硬件 ¥100+ · 全本地运行 · 物理开关断电

[三形态吊坠](#hardware) · [全链路架构](#architecture) · [核心能力](#capabilities) · [部署指南](#quickstart) · [致谢与许可](#credits)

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

**Molo-MomentLog（默录）** 是一套运行在个人设备上的「录音吊坠 → 本地离线转写与多人声纹 → 双模型复盘 → 提醒与知识沉淀」闭环系统：

- 白天佩戴 **¥100+ DIY** 模块化吊坠，手机离线缓存并支持**一键打点**；
- 回家自动同步至 Mac 本地完成 `sherpa-onnx` 离线转写与**多说话人声纹识别**；
- 本机 **Codex + Gemini 双模型** 分段生成工作/生活复盘，明日待办自动写入 **Apple 提醒事项（次日 07:30）**，复盘与经验库以 Markdown 同步至 **iCloud Drive（兼容 Obsidian）**。

> [!IMPORTANT]
> **隐私设计**：音频、声纹与数据库全保存在本机 `~/.molo/`，配合吊坠侧边物理开关直断电池负极。因全链路本地运行并由物理开关兜底，软件层不做私密时段过滤。

---

<a id="architecture"></a>

## 全链路架构

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/architecture-dark.png">
    <img src="docs/media/architecture-light.png" width="100%" alt="Molo 全本地个人 AI 记忆与双模型复盘全链路架构图">
  </picture>
</p>

| 阶段 | 流程 | 关键设计 |
| :--- | :--- | :--- |
| **01 · 采集** | 吊坠录制 `16kHz Opus` 经加密 BLE 传往手机 | `C+` 隐蔽呼吸灯固件；侧边 `SS12D00G3` 硬开关物理断电 |
| **02 · 缓存** | iPhone 离线缓存；白天「设备」页一键打点 | 严格等 Mac 落盘 ACK 后再删本地切片；「今日」时间轴原地编辑/删除 |
| **03 · 计算** | 回家 Wi-Fi 自动异步收包、离线转写与声纹区分 | 解耦队列防积压；工作/生活两段式调度；双模型故障互备、零付费 API 回退 |
| **04 · 闭环** | 待办入提醒事项，复盘与经验沉淀至知识库 | 原生 EventKit 写入次日 `07:30` 提醒；iCloud Markdown 镜像；Bark `molo://` 直达 |

---

<a id="hardware"></a>

## 三形态模块化硬件（¥100+ DIY）

核心物料：`XIAO nRF52840 Sense` + `502030` 带保护板锂电池 + `SS12D00G3` 拨动开关 + PETG 三形态可换后盖打印件（3D 文件见 [`hardware/`](hardware/)）。

<p align="center">
  <img src="hardware/enclosure/stl/00_v3.0真实STL六视角渲染图.png" width="48%" alt="Molo 外壳六视角工程渲染">
  &nbsp;
  <img src="hardware/enclosure/stl/02_硬件入壳与正面外观.png" width="48%" alt="Molo 内部器件排布">
</p>

### 物理硬开关安全接线

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/wiring-dark.png">
    <img src="docs/media/wiring-light.png" width="100%" alt="物理硬开关安全接线示意">
  </picture>
</p>

> [!CAUTION]
> **红线完整直连 `BAT+`，只剪黑线串联开关**；上板前必须用万用表实测正负极性，烙铁停留焊盘不超过 2 秒。

---

<a id="capabilities"></a>

## 仓库结构

| 目录 | 模块 | 说明 |
| :--- | :--- | :--- |
| [`app/ios/`](app/ios/) | **iOS App** | 3 形态 3D 吊坠、一键打点、时间轴标记编辑/删除、对话声纹认领、近 3 天 + 月历复盘、多说话人画像管理 |
| [`server/`](server/) | **Mac 服务端** | 异步高吞吐收包队列、扫码自动设备绑定鉴权、`/admin` 网页控制台 |
| [`asr/`](asr/) | **离线 ASR** | `Qwen3-ASR` + `SenseVoice` + `Silero VAD` + `3D-Speaker` 多人声纹 |
| [`review/`](review/) | **复盘引擎** | 工作/生活两段式调度、Codex + Gemini 双视角、EventKit 提醒、经验库审批与周/月报 |
| [`firmware/`](firmware/) | **吊坠固件** | `C+` 低功耗隐蔽呼吸灯固件与云端编译脚本 |
| [`hardware/`](hardware/) | **3D 外壳** | 挂绳 / 磁吸 / 领夹三形态 PETG 打印件与装机说明 |

---

<a id="quickstart"></a>

## 部署指南

### 1. 初始化 Mac 环境与私有目录（`~/.molo/`）

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./scripts/models.sh

mkdir -p ~/.molo/data ~/.molo/review/state ~/.molo/review/output ~/.molo/bin
cp review/config.example.json ~/.molo/review/config.json
# 编辑 ~/.molo/review/config.json，填入 token、坐标与 Bark Key（选填）
swiftc -O review/molo_ek_reminders.swift -o ~/.molo/bin/molo_ek_reminders
```

### 2. 启动服务与手机扫码配对

```bash
chmod +x review/molo_ctl.sh
./review/molo_ctl.sh start && ./review/molo_ctl.sh status

# 生成配对二维码，iPhone 扫码在 Molo 中打开即可完成绑定
.venv/bin/python server/molo_server.py pair
```

> 外出远程访问建议搭配 **Tailscale** 或 **HTTPS 反向代理**，勿将 HTTP 端口直接暴露公网。

### 3. 编译并安装 `Molo.ipa`

- **Codemagic（免 Xcode 免费云编译）**：导入仓库自动识别 [`codemagic.yaml`](codemagic.yaml)，编译产出 `Molo.ipa` 后用 **SideStore** 自签安装。
- **GitHub Actions**：将 [`docs/github-workflows/build-ipa.yml`](docs/github-workflows/build-ipa.yml) 复制到 `.github/workflows/build-ipa.yml` 手动触发。
- **本机 Xcode**：进入 `app/ios/` 运行 `./configure.sh --no-health`。

---

<a id="credits"></a>

## 致谢与许可

### 致谢

- 感谢开源项目 **余音（[leemingynng-create/yuyin](https://github.com/leemingynng-create/yuyin)）** 带来的启发，促使我复刻并深度扩展出本项目；
- 感谢开源项目 **[JeffreyJiaruiYang/teletine](https://github.com/JeffreyJiaruiYang/teletine)** 在模块化外壳与硬件开关形态上的启发；
- 感谢 [BasedHardware/omi](https://github.com/BasedHardware/omi)、`sherpa-onnx`、`Three.js` 等开源组件（完整版权声明见 [`NOTICE.md`](NOTICE.md)）。

### 开源许可

- **本项目代码**：[PolyForm Noncommercial License 1.0.0](LICENSE)（禁止商用）；
- **硬件与 3D 文件（`hardware/`）**：CC BY-NC 4.0（署名-非商业性使用）；
- **第三方上游组件**：保留其原开源协议与版权声明（见 [`NOTICE.md`](NOTICE.md)）。
