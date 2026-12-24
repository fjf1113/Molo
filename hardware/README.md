# Molo 硬件与三形态模块化外壳

本目录包含 Molo 吊坠的 3D 打印结构文件与尺寸参考：

- `enclosure/`：主壳与可换模块化后盖的参数化源文件（OpenSCAD）、导出件及装配/尺寸核对清单。
- `3ways_petg/`：挂绳、磁吸、领夹三形态 PETG 打印分件。

## 核心硬件方案
- 主控：`Seeed Studio XIAO nRF52840 Sense`（板载 PDM 麦克风 + IMU + BLE）
- 电池：`502030` 软包锂电池（横放于上部，严禁在电池区布置螺丝或让磁铁直接挤压电池）
- 隐私硬开关：`SS12D00G3` 侧边拨动开关（串联负极/黑线，物理断电兜底隐私）

## 安全提示
1. 电池焊接前务必**先剪断黑线再接开关**，上板前用万用表确认正负极性。
2. 麦克风声孔需按 XIAO 官方 STEP 偏移 `0.95 mm` 对齐。

## 许可与致谢
外壳人机工程与物理硬开关设计灵感参考自 [JeffreyJiaruiYang/teletine](https://github.com/JeffreyJiaruiYang/teletine)（PolyForm Noncommercial / CC BY-NC 4.0），本目录设计文件仅限**个人非商业 DIY 自用与开源交流**。
