<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/logo-dark.png">
  <img src="docs/media/logo-light.png" width="92" alt="Molo">
</picture>

# Molo-MomentLog（默录）

**白天随身记录，晚上把一天变成经验。**

一枚可 DIY 的 AI 记忆吊坠，配合 iPhone 与自己的 Mac，<br>
将日常对话整理成时间轴、深度复盘、待办与可持续积累的个人经验库。

<p>
  <a href="https://github.com/fjf1113/Molo/tags"><img src="https://img.shields.io/github/v/tag/fjf1113/Molo?sort=semver&label=version&style=flat-square&color=4f46e5" alt="Version"></a>
  <img src="https://img.shields.io/badge/platform-iOS%2017%2B%20%C2%B7%20macOS-1f2937?style=flat-square" alt="Platform">
  <img src="https://img.shields.io/badge/architecture-Local--First-0f766e?style=flat-square" alt="Local-First">
  <img src="https://img.shields.io/badge/hardware-DIY%20%C2%A5100%2B-d97706?style=flat-square" alt="DIY Hardware">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-PolyForm%20NC%201.0-475569?style=flat-square" alt="License"></a>
</p>

<sub><b>本地转写 · 物理硬断电 · 无需云服务器 · 自签安装</b></sub>

<br>

<a href="https://fjf1113.github.io/Molo/"><img src="docs/media/manual-button.png" alt="在线使用手册 · 三分钟了解 Molo" width="314"></a>

[界面一览](#screenshots) · [本地与同步](#sync) · [核心能力](#features) · [架构与硬件](#architecture) · [快速上手](#quickstart) · [致谢与许可](#credits)

<table>
  <tr>
    <td align="center" valign="top" width="33.3%">
      <a href="hardware/3ways_petg/renders/mode1_lanyard.jpg">
        <img src="hardware/3ways_petg/renders/mode1_lanyard.jpg" width="100%" alt="Molo 颈挂形态">
      </a><br>
      <sub><b>01 · 颈挂</b> — 通勤全天无感佩戴</sub>
    </td>
    <td align="center" valign="top" width="33.3%">
      <a href="hardware/3ways_petg/renders/mode2_magnetic.jpg">
        <img src="hardware/3ways_petg/renders/mode2_magnetic.jpg" width="100%" alt="Molo 磁吸形态">
      </a><br>
      <sub><b>02 · 磁吸</b> — 秒吸衣领、桌面与工牌</sub>
    </td>
    <td align="center" valign="top" width="33.3%">
      <a href="hardware/3ways_petg/renders/mode3_clip.jpg">
        <img src="hardware/3ways_petg/renders/mode3_clip.jpg" width="100%" alt="Molo 领夹形态">
      </a><br>
      <sub><b>03 · 领夹</b> — 会议与户外稳固夹持</sub>
    </td>
  </tr>
</table>

<sub>三形态外壳设计渲染图</sub>

</div>

---

<a id="screenshots"></a>

## 界面一览 · 从一句话，到一条经验

> 🎙️ **原话**　“提醒，明天提交报告。”<br>
> ☑️ **待办**　识别明确指令，自动写入 Apple 提醒事项（可回溯原话）<br>
> 💡 **复盘**　双视角提示：承诺交付前，是否确认了前置依赖与排期风险？<br>
> 📚 **经验**　沉淀进个人经验库：对外承诺截止时间时，同步说明前置依赖与风险

<table>
  <tr>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-marks-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-marks-dark.png">
          <img src="docs/media/screenshots/app-marks-light.png" width="100%" alt="Molo 自定义场景标记与上下文">
        </picture>
      </a><br>
      <sub><b>01 · 场景标记与上下文</b><br>补充背景 · 让复盘更懂此刻</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-review-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-review-dark.png">
          <img src="docs/media/screenshots/app-review-light.png" width="100%" alt="Molo 双视角深度复盘">
        </picture>
      </a><br>
      <sub><b>02 · 双视角深度复盘</b><br>盲点洞察 · 高情商替代表达</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-todos-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-todos-dark.png">
          <img src="docs/media/screenshots/app-todos-light.png" width="100%" alt="Molo 待办与提醒衔接">
        </picture>
      </a><br>
      <sub><b>03 · 待办与原话溯源</b><br>明确指令直入系统提醒</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-playbook-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-playbook-dark.png">
          <img src="docs/media/screenshots/app-playbook-light.png" width="100%" alt="Molo 个人经验库精炼">
        </picture>
      </a><br>
      <sub><b>04 · 个人经验库精炼</b><br>AI 合并去重 · 印证次数沉淀</sub>
    </td>
  </tr>
</table>

<details>
<summary>展开查看更多界面（3D 吊坠控制 · 叙事时间流 · 经验审批收件箱 · App 内 3D 拆解）</summary>
<br>
<table>
  <tr>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-device-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-device-dark.png">
          <img src="docs/media/screenshots/app-device-light.png" width="100%" alt="Molo 3D 吊坠与一键打点">
        </picture>
      </a><br>
      <sub><b>3D 吊坠与一键打点</b><br>支持自定义设备名与三形态切换</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-timeline-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-timeline-dark.png">
          <img src="docs/media/screenshots/app-timeline-light.png" width="100%" alt="Molo 叙事时间流">
        </picture>
      </a><br>
      <sub><b>叙事时间流</b><br>睡眠节律与全天对话一目了然</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-inbox-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-inbox-dark.png">
          <img src="docs/media/screenshots/app-inbox-light.png" width="100%" alt="Molo 待审批经验收件箱">
        </picture>
      </a><br>
      <sub><b>经验审批收件箱</b><br>敏感关系卡片先审后入库</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-explode-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-explode-dark.png">
          <img src="docs/media/screenshots/app-explode-light.png" width="100%" alt="Molo App 内 3D 透视拆解">
        </picture>
      </a><br>
      <sub><b>App 内 3D 透视拆解</b><br>实时查看电池与模块化结构</sub>
    </td>
  </tr>
</table>
</details>

---

<a id="sync"></a>

## 本地部署 · 自己的 Mac，就是记忆中心

**不用租云服务器，不用开公网端口。** 录音只在你自己的设备间流转，语音转写与声纹识别在 Mac 本地完成；想远程同步还是纯本地回家同步，完全按你的习惯自由选择：

| 使用方式 | 工作流程与体验 |
| :--- | :--- |
| 🏠 **纯本地 · 回家自动同步** | 不想折腾远程连接？白天吊坠蓝牙录制、iPhone 离线缓存（可关闭蜂窝录音上传）；晚上回家连上 Wi-Fi 自动续传给 Mac，**确认落盘并校验通过后才清理手机缓存**，自动跑完转写与复盘。 |
| 🌍 **Tailscale · 随时远程同步** | 想在外面也随时同步？两端装好 **Tailscale** 并填入 Mac 的 Tailscale IP 或 MagicDNS 地址，即可免云服务器、免公网 IP 直连家中 Mac——既可以**全天常驻实现外出自动实时同步**（蜂窝上传录音需开启「用流量上传」），也可以**按需开关**（用完即关），灵活适配你的网络习惯。 |
| ☁️ **免连也能收结果** | 支持将纯 Markdown 自动镜像至 **iCloud Drive**（在「文件」或 Obsidian 随时阅读，不需要时可设 `mirror_dirs: []` 关闭）、自动写入 **Apple 提醒事项**，并可选配置 **Bark** 接收脱敏完成通知。 |
| 💻 **携机出差 / 换网直连** | 带着电脑外出时，手机开个人热点连接 Mac，配合已配置的 `.local` 主机名或当前局域网 IP 即可就地同步。 |

> [!NOTE]
> **读写分离 + 离线阅读**：App 独立控制“拉取复盘”与“蜂窝上传录音”——外出关闭蜂窝录音上传时，仍可远程拉取已生成的复盘，大录音留到回家再传；近期复盘、周期报与经验库会自动缓存到手机，地铁、飞机等弱网环境下照常翻阅。

<details>
<summary>展开查看：远程运行小贴士、数据隐私边界与自动复盘条件</summary>

- **家里 Mac 保持在线**：如需白天外出远程同步，可将家里 Mac 设为「插电时自动熄屏但系统不休眠」（不想运行时直接合盖休眠），或部署在常开 Mac mini 上。
- **数据流向透明**：录音采集、手机离线缓存、Mac 端 `sherpa-onnx` 转写、声纹识别与 SQLite 存储均在本地运行；AI 深度复盘通过本机已登录的 Codex / Antigravity 订阅 CLI 执行（不自动回退至按量付费 API），相关转写文本与上下文会提交至所选在线模型服务；示例配置默认包含 iCloud 镜像目录（不需要时可在 `config.json` 将 `mirror_dirs` 设为 `[]` 关闭），Bark 默认关闭且仅发送脱敏状态通知。
- **自动复盘条件**：当天自动复盘巡检会检查转写完成度与手机同步新鲜度；若仅按需短暂开启 Tailscale 上传新录音，建议待状态就绪或稍后重连确认，拉取已生成的复盘则刷新缓存后即可断开离线阅读。
- **安全提醒**：远程访问建议使用 **Tailscale** 或 **HTTPS 反向代理**，切勿将明文 HTTP 端口直接暴露公网。

</details>

---

<a id="features"></a>

## 核心能力 · 记录之后，Molo 还能做什么？

- **01 · 上下文打点、快捷指令自动化与全天节律**
  - **本地转写与声纹**：Mac 本地离线转写并识别多人声纹，串联成全天叙事时间轴。
  - **上下文场景打点**：随时一键打点并添加自定义场景标签与简短说明，**直接为 AI 复盘补充会议主题或事件背景**，让总结更准确全面；同时支持娱乐时段过滤与跨天日程。
  - **快捷指令自动化**：无需付费开发者账号（无 HealthKit 权限），也能用 iOS「快捷指令」联动系统事件（如开启 / 结束体能训练）自动打点标记时段。
  - **健康体征与日历上下文**：支持按需同步健康体征（心率、HRV、睡眠与训练）并入全天时间轴，也支持只读接入 Apple 日历作为复盘辅助背景（关闭开关即清空手机本地待传队列，不影响已上传记录）。
- **02 · 双视角深度复盘、App 内追问与「AI 眼里的你」人物志**
  工作与生活分轨梳理，支持 Codex / Gemini 双模型交叉对照，既复盘推进脉络，也指出沟通盲点与更佳替代表达。除了日 / 周 / 月 / 年与专项区间总结，还可**在 App 内直接对单篇每日复盘发起双模型多轮追问**（或在网页控制台一键复制命令回终端续聊）；「画像」页另提供每月一篇以「人」为中心的**「AI 眼里的你」人物志**（三项纯代码客观行为刻度 + 连贯四段人物白描 + 底部折叠日期佐证依据与反例，不回灌往期人物志正文且支持双视角对照）。
- **03 · 会自己进化的个人经验库**
  从日常对话中提炼可复用的做事原则与沟通心法，支持 AI 一键合并去重、折叠溯源历史原话并记录每条经验的印证次数；人工编辑与手动收藏受保护不被覆盖，敏感关系卡片需先审后入库。
- **04 · 让口头承诺有下文**
  自动提取对话中的待办，符合规则的明确指令（如“提醒，明天提交报告”）可直接写入 Apple 提醒事项，其余模糊承诺放入候选区由你确认，每一条都能追溯原话；所有复盘与经验以纯 Markdown 留存，随时脱离 App 长期归档。

---

<a id="architecture"></a>

## 全链路架构与三形态硬件

<p align="center">
  <a href="docs/media/architecture-light.png">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/architecture-dark.png">
      <img src="docs/media/architecture-light.png" width="100%" alt="Molo 个人 AI 记忆与多视角复盘全链路架构图">
    </picture>
  </a>
</p>

### 三形态模块化吊坠 DIY

核心物料：`Seeed XIAO nRF52840 Sense` + `502030` 带保护板锂电池 + `SS12D00G3` 物理拨动开关 + 7 件模块化 PETG 打印件（物料参考成本约 ¥100+）。

📂 [3D 打印文件（`hardware/3ways_petg/`）](hardware/3ways_petg/) · 📖 [硬件说明（`hardware/README.md`）](hardware/README.md) · ⚡ [预编译固件（`firmware/prebuilt/`）](firmware/prebuilt/)

> 🛠️ **外壳验证进度**：三形态外壳 STL 文件已公开供参考，目前尚未完成实物打印与装配验证（结构参数仍在调试中）。打印前建议先核对实际零件尺寸与装配公差，欢迎社区实测反馈或提交 PR。

> [!CAUTION]
> **电池安全接线红线**：**红线完整直连 `BAT+`，必须先剪断黑线再串联开关**；上板前务必用万用表实测正负极性，烙铁停留焊盘不超过 2 秒。物理开关切断的是电池供电回路（**开关拨至 `OFF` 且拔除 USB-C，方可彻底断电**；插 USB-C 充电时需将开关拨至 `ON` 档）。

<details>
<summary>展开查看：7 件外壳拆解剖视图 & 物理开关安全接线图</summary>
<br>
<p align="center">
  <a href="docs/media/hardware-blueprint-light.png">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/hardware-blueprint-dark.png">
      <img src="docs/media/hardware-blueprint-light.png" width="100%" alt="Molo 7 件模块化 PETG 外壳拆解与内部装配剖视图">
    </picture>
  </a>
</p>
<p align="center">
  <a href="docs/media/wiring-light.png">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/wiring-dark.png">
      <img src="docs/media/wiring-light.png" width="100%" alt="物理硬开关安全接线示意">
    </picture>
  </a>
</p>
</details>

---

<a id="quickstart"></a>

## 快速上手

> [!NOTE]
> **关于 iOS 安装方式**：本项目为个人开源 DIY 项目，未上架 App Store，默认不依赖付费 Apple 开发者账号分发。iOS 端提供免费的 **Codemagic 云编译产出 `Molo.ipa` + SideStore / AltStore 自签安装**（同样支持 GitHub Actions 或本机 Xcode 源码编译签名）；安装后也可先在「设置 → 关于与演示」中开启演示模式预览完整界面。

| 步骤 | 做什么 |
| :--- | :--- |
| **1 · 启动 Mac 服务** | 初始化 Python 虚拟环境与离线语音模型，配置 `~/.molo/review/config.json` 与提醒助手并启动后台服务 |
| **2 · 自签安装 iOS App** | 通过 **Codemagic** 免 Xcode 免费云编译产出 `Molo.ipa` 并用 **SideStore / AltStore** 自签安装（或用本机 Xcode 直接签名运行） |
| **3 · 扫码绑定与配对** | 终端运行 `pair` 生成二维码扫码绑定 Mac，刷入吊坠固件完成蓝牙加密配对即可开始记录 |

<details>
<summary>展开查看：完整部署命令、iOS 编译方式与仓库目录结构</summary>

### 1. 初始化 Mac 环境与私有目录（`~/.molo/`）

> 前置要求：macOS + Python 3.11+；如使用 AI 复盘/追问/人物志，需在本机安装并登录 Codex CLI 与（可选）Antigravity CLI。

```bash
brew install opus
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./scripts/models.sh

mkdir -p ~/.molo/data ~/.molo/review/state ~/.molo/review/output ~/.molo/bin
cp review/config.example.json ~/.molo/review/config.json
# 编辑 ~/.molo/review/config.json：填入服务端访问 token、坐标与 Bark Key（选填）；
# 如不希望同步至 iCloud Drive，可将 mirror_dirs 设为 []
swiftc -O review/molo_ek_reminders.swift -o ~/.molo/bin/molo_ek_reminders
# 设置网页控制台 /admin 登录密码
.venv/bin/python server/molo_server.py set-password
```

#### 从旧版升级手机提醒事项（v1.3.1）

部署时要一并更新 Mac 服务、上面的 `molo_ek_reminders` 工具和 iPhone App。旧工具没有只读的 `lookup` 命令，回执会停在待核对状态。两端使用同一 iCloud 账号，确认手机的苹果提醒事项已同步可写的 Molo 列表。先联网打开一次新版复盘，缓存候选的唯一标识、日期、时区和提前提醒时间。旧缓存要刷新后才支持离线操作。

在「总结 → 每日 → 待办」点「加入提醒」。首次操作需要授权。手机保存成功即生效，Mac 关机不影响已保存的提醒。重连后手机只补传操作回执，Mac 定时复盘任务按备注标识查找本机记录。iCloud 延迟时保持待核对，保留备注中的 `[molo:…]`。手动改过、已完成或存在相同标识的多条提醒需要人工核对。两端互不可见时，避免在网页和手机同时加入同一条待办。

本地回归可运行 `app/ios/Tests/run-reminders.sh` 和 `PYTHONPATH=review:server .venv/bin/python -m unittest test_phone_reminders`。两者都使用模拟数据，不操作真实提醒事项。

### 2. 启动服务与手机扫码配对

```bash
chmod +x review/molo_ctl.sh
./review/molo_ctl.sh start && ./review/molo_ctl.sh status

# 1) 生成一次性配对码与二维码，iPhone 扫码在 Molo 中打开即可完成手机绑定（成功兑换 token 后该配对码即失效）
.venv/bin/python server/molo_server.py pair

# 2) 为复盘引擎申请独立 token：再次运行上面命令生成新配对码，通过 `POST /v1/pair` 兑换后填入
#    ~/.molo/review/config.json 的 `molo_server.token`
# 如需外出远程连接，可在 App 设置或服务端配置中补充 Mac 的 Tailscale IP / MagicDNS 地址
```

### 3. 编译并安装 `Molo.ipa`

- **Codemagic（免 Xcode 免费云编译）**：导入仓库自动识别 [`codemagic.yaml`](codemagic.yaml)，编译产出 `Molo.ipa` 后用 **SideStore** 自签安装。
- **GitHub Actions**：将 [`docs/github-workflows/build-ipa.yml`](docs/github-workflows/build-ipa.yml) 复制到 `.github/workflows/build-ipa.yml` 手动触发。
- **本机 Xcode**：进入 `app/ios/` 运行 `./configure.sh --no-health`（如需原生 HealthKit 权限，可改用带付费开发者签名的完整构建）。

### 4. 仓库目录结构

| 目录 | 模块 | 说明 |
| :--- | :--- | :--- |
| [`app/ios/`](app/ios/) | **iOS App** | 3D 吊坠控制、上下文打点与日历只读接入、时间轴与 X-Ray 透视、双视角复盘与 App 内追问、人物志、离线提醒与经验库 |
| [`server/`](server/) | **Mac 服务端** | 异步收包队列、Silero VAD、扫码配对与鉴权、动态局域网 IP 发现、App 内追问引擎（`molo_chat.py`）、`/admin` 控制台与复盘/人物志 API |
| [`asr/`](asr/) | **离线语音** | 本地语音转写与多人声纹识别 |
| [`review/`](review/) | **复盘引擎** | 双模型多视角复盘、周/月/年与专项总结、每月人物志（`molo_mirror.py`）、AI 经验精炼、EventKit 提醒与 iCloud 同步 |
| [`mcp/`](mcp/) | **只读记忆 MCP** | 本地 Stdio 6 工具只读检索（复盘、待办、原话、人物简报与经验库），支持工位远程工作域硬锁 |
| [`firmware/`](firmware/) | **吊坠固件** | 低功耗蓝牙录音固件与云端编译脚本 |
| [`hardware/`](hardware/) | **3D 外壳** | 挂绳 / 磁吸 / 领夹三形态打印件与装机说明 |

</details>

---


## 健康同步（v1.3.0）

在 iPhone 的 Health Export 设置中开启 JSON、Workouts、心率、HRV 和睡眠分期，选择「Files / iCloud Drive」下的 `Molo/Health`，解锁后点 Export Now。Mac 读取 iCloud 云盘 `Molo/Health/json`，可在访达给该目录选择「保留下载」。自定义目录时用服务端环境变量 `MOLO_HEALTH_DIR` 指向实际包含 JSON 的目录。不要将健康文件或配对信息放进仓库。

在 Molo「设置 → 健康数据」选择接收方式。首次升级时，已有导出目录的 Mac 默认接收 JSON，其他 Mac 保留快捷指令。之后以 Mac 持久化的选择为准。Mac 启动及运行时每五分钟检查文件。iPhone 不增加后台刷新或轮询。系统关闭后台刷新时，Health Export 的无人值守导出时间无法保证，必要时打开它手动导出。Mac 休眠期间的文件在唤醒后补读。

- **iCloud** 只接收 Health Export v1 JSON。普通、极速、远程和补录直传都会返回 HTTP 409。可停用 iPhone 上的健康直传自动化，保留健身开始和结束打签。
- **快捷指令** 暂停 JSON 扫描，允许现有健康接口直传。切回 iCloud 后补扫积压文件。**暂停** 会关闭两种健康导入。切换不删除历史记录，也不会修改 iPhone 的个人自动化。
- 训练按设备本地日期切段。重合至少达到较短一段的 80% 时优先保留已有的健身标签。手动修订或删除的自动标签不会因重复扫描而恢复。只有心率或锻炼分钟数的记录不会生成训练标签。
- 仅在 Mac 已导入并且手机重新连接后刷新「今日」。导出文件由用户管理，导入器不会删除。失败文件将在下次检查时重试。

在 Mac 的项目根目录也可以使用以下命令，切换立即生效。

```sh
python3 scripts/health_sync.py status
python3 scripts/health_sync.py scan
python3 scripts/health_sync.py shortcut
python3 scripts/health_sync.py icloud
python3 scripts/health_sync.py off
```

<a id="credits"></a>

## 致谢与许可

- 感谢开源项目 **余音（[leemingynng-create/yuyin](https://github.com/leemingynng-create/yuyin)）** 带来的启发，促使本项目在其基础上复刻并深度扩展；
- 感谢 **[JeffreyJiaruiYang/teletine](https://github.com/JeffreyJiaruiYang/teletine)** 在模块化外壳与物理硬开关形态上的启发；
- 感谢 [BasedHardware/omi](https://github.com/BasedHardware/omi)、`sherpa-onnx`、`Three.js` 等上游组件（完整版权声明见 [`NOTICE.md`](NOTICE.md)）；
- 特别感谢 **Codex（GPT-6.3-Astra）** 与 **Gemini Neon** 在代码编写与交叉核验上的帮助。

我没有传统的编程基础。Molo 的需求定义、硬件选型、产品打磨与实机验证，都是我一步步完成的，代码则由两位 AI 搭档协助编写与核验。

如果你在使用或阅读源码的过程中发现任何问题，欢迎随时提 Issue、提交 PR，或直接指出不合理的地方。

### 许可与使用范围（源码开放，限非商业用途）

- **本项目原创代码、修改部分与集成版本**：[PolyForm Noncommercial License 1.0.0](LICENSE)（限非商业用途，允许按许可条款修改与分享，禁止商用）；
- **`hardware/` 下的 3D 外壳设计文件**：CC BY-NC 4.0（署名-非商业性使用，允许按许可条款修改与分享，禁止商用）；
- **第三方上游组件**：保留其各自原有许可协议与版权声明（见 [`NOTICE.md`](NOTICE.md)）。

> 请尊重每一位对话参与者的知情权与隐私，在符合当地法规与获得适当同意的前提下使用录音功能。
