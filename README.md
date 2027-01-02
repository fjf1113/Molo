<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/logo-dark.png">
  <img src="docs/media/logo-light.png" width="92" alt="Molo">
</picture>

# Molo-MomentLog（默录）

**白天随身记录，晚上把一天变成经验。**

一枚可 DIY 的 AI 记忆吊坠，配合 iPhone 与自己的 Mac，<br>
将日常对话整理成时间轴、深度复盘、App 内追问、每月人物志与可被 AI 助手调用的私人记忆库。

<p>
  <a href="https://github.com/fjf1113/Molo/tags"><img src="https://img.shields.io/github/v/tag/fjf1113/Molo?sort=semver&label=version&style=flat-square&color=4f46e5" alt="Version"></a>
  <a href="https://github.com/fjf1113/Molo/releases/latest"><img src="https://img.shields.io/badge/download-Release%20IPA-16a34a?style=flat-square" alt="Download IPA"></a>
  <img src="https://img.shields.io/badge/platform-iOS%2017%2B%20%C2%B7%20macOS-1f2937?style=flat-square" alt="Platform">
  <img src="https://img.shields.io/badge/architecture-Local--First-0f766e?style=flat-square" alt="Local-First">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-PolyForm%20NC%201.0-475569?style=flat-square" alt="License"></a>
</p>

<sub><b>本地免费转写 · 物理硬断电 · 无需云服务器 · 现成 IPA 自签安装</b></sub>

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
> ☑️ **待办**　识别明确指令，自动写入 Apple 提醒事项（可回溯原话，离线也能操作）<br>
> 💡 **复盘**　双视角复盘并可在 App 内继续追问：承诺交付前，是否确认了前置依赖与排期风险？<br>
> 📚 **对事**　把行之有效的做法提炼进个人经验库，让下一件事办得更稳、更出色<br>
> 🪞 **对人**　定期生成「AI 眼里的你」人物志，把镜头拉远，看清你这段时间的状态与变化

<table>
  <tr>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-review-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-review-dark.png">
          <img src="docs/media/screenshots/app-review-light.png" width="100%" alt="Molo 双视角每日复盘">
        </picture>
      </a><br>
      <sub><b>01 · 双视角每日复盘</b><br>工作生活分轨 · 双模型交叉对照</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-chat-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-chat-dark.png">
          <img src="docs/media/screenshots/app-chat-light.png" width="100%" alt="Molo App 内双模型追问续聊">
        </picture>
      </a><br>
      <sub><b>02 · App 内随时追问</b><br>切换 Codex / Gemini 多轮深聊</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-mirror-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-mirror-dark.png">
          <img src="docs/media/screenshots/app-mirror-light.png" width="100%" alt="Molo AI 眼里的你人物志">
        </picture>
      </a><br>
      <sub><b>03 · 「AI 眼里的你」</b><br>客观行为刻度 · 阶段人物侧写</sub>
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
<summary>展开查看更多界面（人物志佐证 · 场景打点 · 离线待办 · 状态总览 · 标题字体 · 健康同步 · 3D 吊坠 · 叙事时间流）</summary>
<br>
<table>
  <tr>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-mirror-detail-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-mirror-detail-dark.png">
          <img src="docs/media/screenshots/app-mirror-detail-light.png" width="100%" alt="Molo 人物志双视角与佐证反例">
        </picture>
      </a><br>
      <sub><b>人物志双视角与佐证</b><br>四段白描 · 可展开日期依据与反例</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-marks-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-marks-dark.png">
          <img src="docs/media/screenshots/app-marks-light.png" width="100%" alt="Molo 自定义场景标记与上下文">
        </picture>
      </a><br>
      <sub><b>场景标记与上下文</b><br>补充会议背景 · 让复盘更懂此刻</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-todos-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-todos-dark.png">
          <img src="docs/media/screenshots/app-todos-light.png" width="100%" alt="Molo 待办与离线提醒衔接">
        </picture>
      </a><br>
      <sub><b>待办与原话溯源</b><br>明确指令直入提醒 · 离线可加入</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-settings-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-settings-dark.png">
          <img src="docs/media/screenshots/app-settings-light.png" width="100%" alt="Molo 离线优先设置总览">
        </picture>
      </a><br>
      <sub><b>一眼看清同步状态</b><br>吊坠 / 手表 / 定位 / 提醒状态总览</sub>
    </td>
  </tr>
  <tr>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-title-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-title-dark.png">
          <img src="docs/media/screenshots/app-title-light.png" width="100%" alt="Molo 首页标题与字体自定义">
        </picture>
      </a><br>
      <sub><b>首页标题个性化</b><br>12 款字体 · 3 档字号 · 5 种字效</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-health-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-health-dark.png">
          <img src="docs/media/screenshots/app-health-light.png" width="100%" alt="Molo 健康数据同步方式切换">
        </picture>
      </a><br>
      <sub><b>灵活同步健康体征</b><br>iCloud JSON 与快捷指令自由切换</sub>
    </td>
    <td align="center" valign="top" width="25%">
      <a href="docs/media/screenshots/app-device-light.png">
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="docs/media/screenshots/app-device-dark.png">
          <img src="docs/media/screenshots/app-device-light.png" width="100%" alt="Molo 3D 吊坠与一键打点">
        </picture>
      </a><br>
      <sub><b>3D 吊坠与一键打点</b><br>三形态实时预览 · 随时记录此刻</sub>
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
  </tr>
</table>
</details>

---

<a id="sync"></a>

## 本地部署 · 自己的 Mac，就是记忆中心

**不用租云服务器，不用开公网端口。** 录音只在你自己的设备间流转，语音转写与声纹识别在 Mac 本地免费完成；想远程同步还是纯本地回家同步，完全按你的习惯自由选择：

| 使用方式 | 工作流程与体验 |
| :--- | :--- |
| 🏠 **纯本地 · 回家自动同步** | 不想折腾远程连接？白天吊坠蓝牙录制、iPhone 离线缓存（可关闭蜂窝录音上传）；晚上回家连上 Wi-Fi 自动续传给 Mac，**确认落盘并校验通过后才清理手机缓存**，自动跑完转写与复盘。 |
| 🌍 **Tailscale · 随时远程同步** | 想在外面也随时同步？两端装好 **Tailscale** 并填入 Mac 的 Tailscale IP 或 MagicDNS 地址，即可免云服务器、免公网 IP 直连家中 Mac——既可以**全天常驻实现外出自动实时同步**（蜂窝上传录音需开启「用流量上传」），也可以**按需开关**（用完即关）。 |
| ☁️ **免连也能收结果** | 支持将纯 Markdown 自动镜像至 **iCloud Drive**（在「文件」或 Obsidian 随时阅读，不需要时可设 `mirror_dirs: []` 关闭）、通过 iCloud 同步 **Apple 提醒事项**，并可选配置 **Bark** 接收脱敏完成通知。 |
| 💻 **携机出差 / 换网直连** | 带着电脑外出时，手机开个人热点连接 Mac，配合已配置的 `.local` 主机名或当前局域网 IP 即可就地同步。 |

> [!NOTE]
> **离线也能用得顺手**：App 独立控制“拉取复盘”与“蜂窝上传录音”，出门关闭蜂窝录音上传时仍可按需拉取复盘；近期复盘、往日时间轴与经验库会自动缓存到手机，地铁、飞机等弱网环境下照常翻看，也能直接把待办加入 Apple 提醒事项或撤销已添加的提醒。

<details>
<summary>展开查看：远程运行小贴士、数据隐私边界与自动复盘条件</summary>

- **家里 Mac 保持在线**：如需白天外出远程同步，可将家里 Mac 设为「插电时自动熄屏但系统不休眠」（不想运行时直接合盖休眠），或部署在常开 Mac mini 上。
- **数据流向透明**：录音采集、手机离线缓存、Mac 端 `sherpa-onnx` 转写、声纹识别与 SQLite 存储均在本地运行；AI 复盘、App 内追问与人物志通过本机已登录的 Codex / Antigravity 订阅 CLI 执行（不自动回退至按量付费 API），相关转写文本与上下文会提交至所选在线模型服务；示例配置默认包含 iCloud 镜像目录（不需要时可在 `config.json` 将 `mirror_dirs` 设为 `[]` 关闭），Bark 默认关闭且仅发送脱敏状态通知。
- **软硬双层隐私保护**：硬件物理开关（拨至 `OFF` 且拔除 USB-C）彻底断电兜底；软件端同时支持私密标签与排除复盘标记过滤（覆盖复盘、日历上下文、App 内追问、人物志与 MCP 检索）。
- **自动复盘条件**：当天自动复盘巡检会检查转写完成度与手机同步新鲜度；若仅按需短暂开启 Tailscale 上传新录音，建议待状态就绪或稍后重连确认，拉取已生成的复盘则刷新缓存后即可断开离线阅读。
- **安全提醒**：远程访问建议使用 **Tailscale** 或 **HTTPS 反向代理**，切勿将明文 HTTP 端口直接暴露公网。

</details>

---

<a id="features"></a>

## 核心能力 · 记录之后，Molo 还能做什么？

- **01 · 把对话、日程、体征和背景拼进同一天**
  - **本地免费转写与声纹**：Mac 本地离线转写并识别多位发言人（支持多别名区分同名、网页后台波形截段录声纹与一键标路人），串联成全天叙事时间轴，支持按日期离线翻看与一键回到今天。
  - **上下文打点与场景卡片**：随时一键打点并补一句会议主题或事件背景，让 AI 复盘更懂来龙去脉；活动区间标记可自动接管时间轴分段并复用复盘流程生成精炼场景卡片，同时支持娱乐时段过滤与跨天日程。
  - **日历、健康与快捷指令联动**：可只读接入 **Apple 日历** 补充当天安排（关闭即清空本地待传队列）；支持通过 **iCloud（Health Export）** 或 **iOS 快捷指令** 同步心率、HRV、睡眠与运动数据（无需付费开发者账号，也能在开启 / 结束体能训练时自动打点），并可在今日页通过 **X-Ray** 透视体征与设备状态。
  - **个性化与清晰状态**：设置首页一眼看清吊坠、手表、定位与提醒同步状态；设备页左上角支持自定义标题名称、12 款字体（含 2 款内置中文艺术字）、3 档字号与 5 种字效。
- **02 · 双视角深度复盘 & App 内追问**
  「总结」页按 **每日 / 周期 / 经验 / 画像** 四栏平铺，覆盖从单日事件到长期认知的完整闭环：
  - **工作与生活分轨复盘**：支持 Codex / Gemini 双模型交叉对照，既梳理推进脉络，也挑出沟通盲点并给出高情商替代表达；除每日复盘外，还可按需生成周报、月报、年报或自选几天做专项总结。
  - **App 内随时追问**：看完某篇每日复盘意犹未尽时，**不用切电脑，直接在手机里向 Codex 或 Gemini 发起多轮追问**（也可在网页后台复制命令回本地终端续聊）。
- **03 · 「AI 眼里的你」人物志（对人）**
  「复盘」聚焦每一件具体的事，「画像」则把视角拉回到**你这个人本身**——定期以三项客观行为刻度（精力投向、表达强度、承诺密度）搭配四段人物白描与底部折叠日期佐证及反例，像一面诚实的镜子，帮你看清这段时间真正在意什么、如何与人相处、状态正在发生什么变化（支持双视角对照与一键复制给其他 AI；近 30 天满 7 个有效复盘日可试看快照，上月满 15 天可手动生成正式篇，满 20 天次月初自动归档）。
- **04 · 会自己进化的个人经验库（对事）**
  以每一件做过、聊过的具体事情为线索，自动提炼可复用的做事方法与沟通原则，帮你把下一件事办得更稳、更出色。支持 AI 一键合并去重、折叠溯源历史原话并累计印证次数；人工编辑与手动收藏受保护不被覆盖，敏感的亲密关系卡片需先由你审批后再入库。
- **05 · 离线也能落地的提醒与开放笔记**
  自动提取对话中的待办并按原话识别日期时间（支持跨日改期与模糊日期确认）：符合规则的明确指令（如“提醒，明天提交报告”）可直接写入 Apple 提醒事项，其余模糊承诺放入候选区由你勾选；**出门没连家里电脑也能在手机上离线加入或撤销提醒**，重连 Mac 后自动按回执核对防重复。所有复盘与经验以纯 Markdown 留存，随时脱离 App 长期归档。
- **06 · 把记住的一切交给 AI 助手调用（本地只读 MCP）**
  内置只读记忆 MCP 服务，让你的 Codex 或 Antigravity 按需检索历史复盘、待办、原话语境、人物简报与经验库——**会前 3 分钟快速备会、一键起草周报月报、核对过往承诺原话**都能直接用上真实经历。本机直连零公网暴露、严格只读不改主库；如果在公司电脑经 Tailscale 远程调用，支持服务端强制锁定只查工作内容，不碰私人生活（详细过滤范围与隐私边界见 [`mcp/README.md`](mcp/README.md)）。

---

<a id="architecture"></a>

## 全链路架构与三形态硬件

<p align="center">
  <a href="docs/media/architecture-light.png">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/architecture-dark.png">
      <img src="docs/media/architecture-light.png" width="100%" alt="Molo 个人 AI 记忆、多视角复盘与只读 MCP 全链路架构图">
    </picture>
  </a>
</p>

<details>
<summary>展开查看：软硬件一体完整产品全景图（自动适配浅 / 深色 · 建议点击放大 / 收藏）</summary>
<br>
<p align="center">
  <a href="docs/media/panorama-light.png">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/panorama-dark.png">
      <img src="docs/media/panorama-light.png" width="100%" alt="Molo 默录软硬件一体 AI 记忆全景工作流与架构长图">
    </picture>
  </a>
</p>
</details>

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
> **关于 iOS 安装方式**：本项目为个人开源 DIY 项目，未上架 App Store，默认不依赖付费 Apple 开发者账号分发。最省事的方式是直接到 **[GitHub Releases](https://github.com/fjf1113/Molo/releases/latest)** 下载已编译优化的未签名 `Molo-*-unsigned.ipa`（约 10 MB），使用 **SideStore / AltStore / BariStore** 等工具自签安装；同时也支持通过 Codemagic、GitHub Actions 或本机 Xcode 源码编译签名。装好后可先在「设置 → 关于与演示」中开启演示模式预览完整界面。

| 步骤 | 做什么 |
| :--- | :--- |
| **1 · 启动 Mac 服务** | 初始化 Python 虚拟环境与离线语音模型，配置 `~/.molo/review/config.json` 与提醒助手并启动后台服务 |
| **2 · 自签安装 iOS App** | 前往 **[GitHub Releases](https://github.com/fjf1113/Molo/releases/latest)** 下载现成 IPA 自签安装（或通过 Codemagic / 本机 Xcode 自行编译） |
| **3 · 扫码绑定与配对** | 终端运行 `pair` 生成二维码扫码绑定 Mac，刷入吊坠固件完成蓝牙加密配对即可开始记录 |

<details>
<summary>展开查看：完整 Mac 部署命令、iOS 编译方式与仓库目录结构</summary>

### 1. 初始化 Mac 环境与私有目录（`~/.molo/`）

> 前置要求：macOS + Homebrew + Xcode Command Line Tools（提供 `swiftc`）+ Python 3.11+；如使用 AI 复盘 / App 内追问 / 人物志，需在本机安装并登录 Codex CLI 与（可选）Antigravity CLI。

```bash
brew install opus
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./scripts/models.sh

mkdir -p ~/.molo/data ~/.molo/review/state ~/.molo/review/output ~/.molo/bin
cp review/config.example.json ~/.molo/review/config.json
# 编辑 ~/.molo/review/config.json：
# - 填入坐标、Bark Key（选填），如不希望同步至 iCloud Drive 可将 mirror_dirs 设为 []；
# - 独立安装 Codex CLI 时请核对 llm.codex_cmd 路径；未装 Antigravity 时可将 llm.second_opinion.enabled 设为 false
swiftc -O review/molo_ek_reminders.swift -o ~/.molo/bin/molo_ek_reminders
# 首次授权并核查可用的 Apple 提醒事项列表
~/.molo/bin/molo_ek_reminders probe
# 设置网页控制台 /admin 登录密码
.venv/bin/python server/molo_server.py set-password
```

### 2. 启动服务与手机扫码配对

```bash
chmod +x review/molo_ctl.sh
./review/molo_ctl.sh start
# 等待几秒让本地服务启动就绪后再查看状态
./review/molo_ctl.sh status

# 1) 手机扫码绑定：生成一次性配对码与二维码，iPhone 扫码在 Molo 中打开完成绑定（兑换成功后该码即失效）
.venv/bin/python server/molo_server.py pair

# 2) 为复盘引擎申请独立只读 token：再次运行上面 `pair` 命令获取新的配对链接，取出其中 `c=` 后的配对码并兑换：
curl -sS -X POST http://127.0.0.1:4450/v1/pair \
  -H 'Content-Type: application/json' \
  -d '{"code":"替换为第二次配对链接中的c参数","name":"Molo Review"}'
# 将返回的 `token` 填入 ~/.molo/review/config.json 的 `molo_server.token`，
# 并用返回的 `device_id`（替换为实际数字，勿带尖括号，勿误填手机 ID）绑定只读角色：
.venv/bin/python server/molo_server.py list-devices
.venv/bin/python server/molo_server.py bind-device 2 readonly_agent
# 如需外出远程连接，可在 App 设置或服务端配置中补充 Mac 的 Tailscale IP / MagicDNS 地址
```

### 3. 获取或自行编译 `Molo.ipa`

- **直接下载（推荐）**：前往 **[GitHub Releases](https://github.com/fjf1113/Molo/releases/latest)** 下载未签名 `Molo-*-unsigned.ipa`，通过 **SideStore / AltStore / BariStore** 自签安装。
- **Codemagic（免 Xcode 免费云编译）**：导入仓库自动识别 [`codemagic.yaml`](codemagic.yaml)（Release 优化打包），产出 `Molo.ipa` 后自签安装。
- **GitHub Actions**：将 [`docs/github-workflows/build-ipa.yml`](docs/github-workflows/build-ipa.yml) 复制到 `.github/workflows/build-ipa.yml` 手动触发。
- **本机 Xcode**：进入 `app/ios/` 运行 `./configure.sh --no-health`（如需原生 HealthKit 权限，可改用带付费开发者签名的完整构建）。

### 4. 仓库目录结构

| 目录 | 模块 | 说明 |
| :--- | :--- | :--- |
| [`app/ios/`](app/ios/) | **iOS App** | 3D 吊坠控制、上下文打点与日历只读接入、时间轴与 X-Ray 透视、双视角复盘与 App 内追问、人物志、离线提醒与经验库 |
| [`server/`](server/) | **Mac 服务端** | 异步收包队列、Silero VAD、扫码配对与鉴权、动态局域网 IP 发现、App 内追问引擎（`molo_chat.py`）、`/admin` 控制台与复盘/人物志 API |
| [`asr/`](asr/) | **离线语音** | 本地语音转写与多人声纹识别 |
| [`review/`](review/) | **复盘引擎** | 双模型多视角复盘、周/月/年与专项总结、每月人物志（`molo_mirror.py`）、AI 经验精炼、EventKit 提醒与 iCloud 同步 |
| [`mcp/`](mcp/) | **只读记忆 MCP** | 本地 Stdio 6 工具只读检索（复盘、待办、原话、人物简报与经验库），支持跨机远程工作域硬锁 |
| [`firmware/`](firmware/) | **吊坠固件** | 低功耗蓝牙录音固件与云端编译脚本 |
| [`hardware/`](hardware/) | **3D 外壳** | 挂绳 / 磁吸 / 领夹三形态打印件与装机说明 |

</details>

<details>
<summary>展开查看：进阶配置（健康数据同步 · 离线提醒事项 · 只读 MCP 接入）</summary>

### 1. 健康数据同步（iCloud JSON / 快捷指令 / 暂停）

- **使用 Health Export 经 iCloud 导入**：在 iPhone 的 Health Export 中开启 JSON、Workouts、心率、HRV 与睡眠分期，导出目录选 iCloud Drive 下的 `Molo/Health`（确认导出后的 JSON 文件位于 `iCloud Drive/Molo/Health/json/`；Mac 端在访达可对该目录勾选「保留下载」，如需自定义路径可在 `~/.molo/server.env` 中配置 `MOLO_HEALTH_DIR` 后重启服务）。Mac 运行时每 5 分钟检查新文件，休眠期间导出的文件会在唤醒后自动补读；切勿将健康文件放进仓库。
- **在 App 或终端切换方式**：打开 Molo「设置 → 健康数据」即可在 **iCloud 云盘 · JSON**、**快捷指令直传**、**暂停健康同步** 三者间互斥切换（切换不删除历史记录，也不会修改手机上的个人自动化；与已有健身标签重合度达到较短一段 80% 时优先保留现有标签，避免重复）。终端也可按顺序操作：

```sh
python3 scripts/health_sync.py icloud    # 或 shortcut / off
python3 scripts/health_sync.py scan
python3 scripts/health_sync.py status
```

### 2. iPhone 离线写入与撤销 Apple 提醒事项

- 升级时请同步更新 Mac 服务、`~/.molo/bin/molo_ek_reminders` 工具与 iPhone App（两端登录同一 iCloud 账号并确认存在可写的 `Molo` 提醒列表）。
- 首次联网打开一次新版复盘完成缓存后，即可在「总结 → 每日 → 待办」离线点击「加入提醒」或撤销；手机保存成功即生效（不受 Mac 关机影响），重连后手机仅补传回执、Mac 按备注中的 `[molo:…]` 标识只读核对防重。请勿删除备注标识，也尽量避免两端互不可见时同时加入同一条待办。

### 3. 接入只读记忆 MCP（让 Codex / Antigravity 调用你的记忆）

完整安装、本机双端注册及 Tailscale + 受限 OpenSSH 跨机工作域硬锁配置，请参阅 [`mcp/README.md`](mcp/README.md)。

</details>

---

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
