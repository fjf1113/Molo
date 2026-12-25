<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/logo-dark.png">
  <img src="docs/media/logo-light.png" width="88" alt="Molo">
</picture>

# Molo-MomentLog（默录）

**个人全链路 AI 记忆吊坠与多视角复盘系统** · `¥100+ DIY` · `全本地运行` · `物理开关断电`

[界面一览](#screenshots) · [核心特性](#features) · [全链路架构](#architecture) · [模块化硬件](#hardware) · [部署指南](#quickstart) · [致谢与许可](#credits)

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

**Molo-MomentLog（默录）** 是一款完全运行在你自己设备上的 **个人 AI 记忆与成长系统**。
无需云端订阅，也无需担心隐私外泄——白天戴上一枚轻巧的模块化小吊坠，晚上回到家，它会自动把零散对话整理成清晰的时间轴、深度复盘、待办提醒与可复用的个人经验库。

---

<a id="screenshots"></a>

## 界面一览（自动适配浅色 / 深色模式）

<table>
  <tr>
    <td align="center" width="25%">
      <a href="docs/media/screenshots/app-device-light.jpg">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-device-dark.jpg">
          <img src="docs/media/screenshots/app-device-light.jpg" width="100%" alt="Molo 3D 吊坠与一键打点">
        </picture>
      </a><br>
      <sub><b>设备与一键打点</b><br>3D 形态切换 · 随时记录此刻</sub>
    </td>
    <td align="center" width="25%">
      <a href="docs/media/screenshots/app-marks-light.jpg">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-marks-dark.jpg">
          <img src="docs/media/screenshots/app-marks-light.jpg" width="100%" alt="Molo 自定义场景标记与体征">
        </picture>
      </a><br>
      <sub><b>场景标记与体征</b><br>心率压力联动 · 娱乐自动过滤</sub>
    </td>
    <td align="center" width="25%">
      <a href="docs/media/screenshots/app-review-light.jpg">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-review-dark.jpg">
          <img src="docs/media/screenshots/app-review-light.jpg" width="100%" alt="Molo 双模型深度复盘">
        </picture>
      </a><br>
      <sub><b>双视角深度复盘</b><br>盲点洞察 · 高情商替代话术</sub>
    </td>
    <td align="center" width="25%">
      <a href="docs/media/screenshots/app-playbook-light.jpg">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-playbook-dark.jpg">
          <img src="docs/media/screenshots/app-playbook-light.jpg" width="100%" alt="Molo 个人经验库精炼">
        </picture>
      </a><br>
      <sub><b>个人经验库精炼</b><br>AI 合并去重 · 印证次数渐变</sub>
    </td>
  </tr>
</table>

<details>
<summary>展开查看更多界面截图（叙事时间流 · 待办提醒 · 经验审批 · App 内 3D 透视拆解）</summary>
<br>
<table>
  <tr>
    <td align="center" width="25%">
      <a href="docs/media/screenshots/app-timeline-light.jpg">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-timeline-dark.jpg">
          <img src="docs/media/screenshots/app-timeline-light.jpg" width="100%" alt="Molo 叙事时间流">
        </picture>
      </a><br>
      <sub><b>叙事时间流</b><br>睡眠与全天对话一目了然</sub>
    </td>
    <td align="center" width="25%">
      <a href="docs/media/screenshots/app-todos-light.jpg">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-todos-dark.jpg">
          <img src="docs/media/screenshots/app-todos-light.jpg" width="100%" alt="Molo 待办与提醒衔接">
        </picture>
      </a><br>
      <sub><b>待办提醒衔接</b><br>原话溯源 · 一键入系统提醒</sub>
    </td>
    <td align="center" width="25%">
      <a href="docs/media/screenshots/app-inbox-light.jpg">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-inbox-dark.jpg">
          <img src="docs/media/screenshots/app-inbox-light.jpg" width="100%" alt="Molo 待审批经验收件箱">
        </picture>
      </a><br>
      <sub><b>经验审批收件箱</b><br>敏感关系卡片先审后入库</sub>
    </td>
    <td align="center" width="25%">
      <a href="docs/media/screenshots/app-explode-light.jpg">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-explode-dark.jpg">
          <img src="docs/media/screenshots/app-explode-light.jpg" width="100%" alt="Molo App 内 3D 透视拆解">
        </picture>
      </a><br>
      <sub><b>App 内 3D 拆解</b><br>实时透视电池与模块化结构</sub>
    </td>
  </tr>
</table>
</details>

---

<a id="features"></a>

## 核心特性

- **无感记录，物理断电守住隐私**
  可自由切换挂绳、磁吸、领夹三种佩戴方式，手机端自动离线缓存；侧边配备物理硬开关，想停就一拨断电，录音、声纹与数据全部留在你自己的电脑里。
- **看懂每一天的对话、节律与状态**
  自动离线转写并识别不同说话人，生成全天时间轴；支持接入健康体征数据（心率、HRV、睡眠等），直观呈现全天专注与压力波动。
- **灵活打点与自定义场景标签**
  随时一键打点标记重要时刻，支持跨天日程、自定义标签名称与图标，也可配合系统「快捷指令」实现自动化记录。
- **多视角 AI 复盘，覆盖日 / 周 / 月 / 年与专项区间**
  按工作与生活分轨复盘，支持双模型交叉对照，既梳理事物推进，也发现沟通盲点与更佳表达；除了每日复盘，还可随时生成周报、月报、年报，或任选几天发起专项总结。
- **从对话中长出你的个人经验库**
  自动提炼可复用的做事原则与沟通心法，支持一键 AI 精炼去重、折叠溯源历史原话，并记录每条准则的反复印证次数；人工编辑与手动收藏的经验永久锁定，不被覆盖。
- **追问深聊 & 待办无缝衔接**
  复盘看完意犹未尽，可一键调起本地 AI 终端继续追问，并将满意结论直接存入经验库；日常口头承诺可自动转为系统提醒事项（提醒时间自由定制），所有复盘与经验均以纯 Markdown 同步至 iCloud Drive，兼容 Obsidian 等笔记软件。
- **内置完整演示模式**
  无需先买硬件或搭建服务端，在 App 中开启「演示模式」即可用全虚构数据体验完整功能。

---

<a id="architecture"></a>

## 全链路架构

<p align="center">
  <a href="docs/media/architecture-light.png">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/architecture-dark.png">
      <img src="docs/media/architecture-light.png" width="100%" alt="Molo 全本地个人 AI 记忆与双模型复盘全链路架构图">
    </picture>
  </a>
</p>

| 阶段 | 流程 | 关键设计 |
| :--- | :--- | :--- |
| **01 · 采集** | 吊坠录制 `16kHz Opus` 经加密 BLE 传往手机 | 低功耗隐蔽呼吸灯固件；侧边 `SS12D00G3` 硬开关直断电源 |
| **02 · 缓存** | iPhone 离线缓存 + 快捷打点与自定义标签 | 严格等 Mac 落盘 ACK 后再清缓存；支持自定义图标、跨天标记与系统快捷指令联动 |
| **03 · 计算** | Mac 本地异步转写、多人声纹识别与体征对齐 | 解耦队列防积压；本地 CLI 双模型互备（零付费 API 回退）；任务实时进度可视化 |
| **04 · 闭环** | 复盘、周期汇总、经验沉淀与提醒同步 | 原生 EventKit 提醒；两层精炼经验库；一键复制 CLI 续聊；iCloud Markdown 镜像与通知直达 |

---

<a id="hardware"></a>

## 三形态模块化硬件

核心物料：`XIAO nRF52840 Sense` + `502030` 带保护板锂电池 + `SS12D00G3` 拨动开关 + 7 件模块化 PETG 打印件（3D STL 文件见 [`hardware/3ways_petg/`](hardware/3ways_petg/)）。

<p align="center">
  <a href="docs/media/hardware-blueprint-light.png">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/hardware-blueprint-dark.png">
      <img src="docs/media/hardware-blueprint-light.png" width="100%" alt="Molo 7 件模块化 PETG 外壳拆解与内部装配剖视图">
    </picture>
  </a>
</p>

### 物理硬开关安全接线

<p align="center">
  <a href="docs/media/wiring-light.png">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/wiring-dark.png">
      <img src="docs/media/wiring-light.png" width="100%" alt="物理硬开关安全接线示意">
    </picture>
  </a>
</p>

> [!CAUTION]
> **红线完整直连 `BAT+`，只剪黑线串联开关**；上板前必须用万用表实测正负极性，烙铁停留焊盘不超过 2 秒。

---

<a id="capabilities"></a>

## 仓库结构

| 目录 | 模块 | 说明 |
| :--- | :--- | :--- |
| [`app/ios/`](app/ios/) | **iOS App** | 3D 吊坠控制、快捷打点与自定义标签、时间轴与体征节律、声纹认领、多视角复盘、周期汇总、经验库与内置演示模式 |
| [`server/`](server/) | **Mac 服务端** | 异步收包队列、扫码配对与最小权限鉴权、`/admin` 网页控制台（实时进度、CLI 续聊、经验库管理） |
| [`asr/`](asr/) | **离线语音** | 本地语音转写、人声检测与多人声纹识别 |
| [`review/`](review/) | **复盘引擎** | 双模型多视角复盘、周/月/年与自定义区间总结、AI 经验精炼合并、系统提醒与 iCloud 同步 |
| [`firmware/`](firmware/) | **吊坠固件** | 低功耗蓝牙录音固件与云端编译脚本 |
| [`hardware/`](hardware/) | **3D 外壳** | 挂绳 / 磁吸 / 领夹三形态打印件与装机说明 |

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
