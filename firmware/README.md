# Molo 吊坠固件（`1.0.5-molo1` · C+ 隐蔽呼吸灯）

适用于 `Seeed Studio XIAO nRF52840 Sense`，基于上游 `BasedHardware/omi` `Friend_v1.0.4` 深度定制：

- **独立身份广播**：蓝牙广播名为 **`Molo-XXXX`**（芯片固定地址后 4 位），制造商标识 `0x4D`（`M`），控制服务 UUID `4D6F6C6F-...`；
- **全链路蓝牙加密**：强制 LE Secure Connections 加密连接（未加密连接超时自动断开），支持 App 内一键解绑；
- **C+ 隐蔽呼吸灯策略**（`main.c`）：
  - **开机回执**：蓝灯亮 `300 ms` → 灭 `150 ms`；
  - **已加密连接**：蓝灯亮 `300 ms` 后**全灭隐身**（省电且不引人注目）；
  - **未连接/断连提醒**：每 `2 s` 轻闪一次红灯 `80 ms`，提醒检查手机连接。
- **启动保护与自救**（`molo_boot.c`）：OTA 升级后软复位确保外设干净启动；若连续异常重启超过 6 次，自动退回蓝牙 DFU 升级模式防变砖。

## 云端编译（推荐，免本机装 3GB SDK）

1. 将 [`docs/github-workflows/build-firmware.yml`](../docs/github-workflows/build-firmware.yml) 复制到仓库 `.github/workflows/build-firmware.yml`；
2. 在 GitHub 仓库 **Actions → Build Molo Firmware (LED C+)** 点击 **Run workflow**；
3. 约 4 分钟后在产物 `molo-firmware-1.0.5-molo1` 中下载：
   - `molo-1.0.5-molo1.uf2`：USB 连电脑，快速双击主板复位键出现 `XIAO-SENSE` U 盘后直接拖入，约 5 秒刷完重启；
   - `molo-1.0.5-molo1.zip`：放入 `firmware/prebuilt/` 可随 iOS App 通过蓝牙 OTA 升级。

> 如果之前刷过旧版固件，刷完新固件后请在 iPhone「设置 → 蓝牙」中先**忽略旧设备**，再打开 Molo 重新搜索并配对 **`Molo-XXXX`**。

## 本地编译（可选）

```bash
chmod +x firmware/build.sh
./firmware/build.sh
```
产物位于 `firmware/out/molo-1.0.5-molo1.uf2` 与 `firmware/out/molo-1.0.5-molo1.zip`。
