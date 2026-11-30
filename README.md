# 将 YYH2913 http-uboot 移植到 Gemtek W1701K

> 本仓库是 [`YYH2913/http-uboot`](https://github.com/YYH2913/http-uboot)（XR1710G）的 **W1701K 移植版**，
> 源码、CI 与 Release 都在本仓库。当前发布见 [release `w1701k_261201`](https://github.com/tenderness030/http-uboot-w1701k/releases/tag/w1701k_261201)。

## 目标

把基于 U-Boot、带 Web 恢复界面的 bootloader 移植到 Q Fiber / Gemtek **W1701K**（Airoha AN7581，双 2.5GbE，512 MiB SPI-NAND）。移植完成后具备：

- 开机长按 reset 进入 `http://192.168.255.1` Web 恢复界面，内置 DHCP server，PC 接网线自动获址；
- 上传固件写 `ubi:fit`，支持 **UBI 2.0 / 1.5 / 1.0** 三种布局校验，布局错配在**擦写之前**拒绝；
- `http://192.168.255.1/backup.html` 只读备份整片 512 MiB SPI-NAND 数据区或单个 MTD 分区；
- HTTP 上传 U-Boot chainloader（`/upload/uboot`），非法镜像被 magic 校验拒绝且不擦写 flash；
- U-Boot 命令行、`mtd`/`ubi` 卷操作、环境变量 `saveenv` 均可用；
- 刷入 `w1701k-chainloader-slot.bin` 到 `0x600000` 即完成安装。

## 依据

| 设备 | 关系 |
| --- | --- |
| XR1710G | http-uboot 原生支持。与 W1700K 同为 AN7581、网络与分区布局相同，仅 10G PHY 从 RTL8261N 变 RTL8261BE、LED 引脚不同 |
| W1700K | hurrian 提供 chainloader DTS/defconfig（commit `98c3dd6`）；板载 **Zigbee / 蓝牙 / GPS** |
| **W1701K** | 与 W1700K 近亲，但只有两个 2.5G 口（无 10G、无千兆）；gsw_port1-4 禁用、pcie1 空置 |

> 此处「相同」只指 **SoC / 网络 / 分区布局**，用于说明恢复逻辑可复用；**板载外设不在此列**。Zigbee / 蓝牙 / GPS 是 W1700K 的配置，不代表 XR1710G 或 W1701K 也具备——W1701K 本移植不涉及这些外设。

三者 **UBI2 分区布局完全一致**，SoC 同为 AN7581，恢复逻辑通用：

```
vendor      0x00000000  0x00600000  (ro)
chainloader 0x00600000  0x00100000  (ro)
ubi         0x00700000  0x1f700000  (ubootenv/ubootenv2/uboot/fit/factory/recovery/rootfs_data)
reserved    0x01fe0000  0x00200000  (ro, BMT)
```

## 硬件差异（移植核心）

| 项 | XR1710G / W1700K | **W1701K** |
| --- | --- | --- |
| WAN/LAN | 10G 外部 RTL8261 PHY @ MDIO 5/8，极性反转 | 2.5G 内部 PHY：LAN=phy14(reset GPIO46)、WAN=phy15(reset GPIO27) |
| u-boot 恢复网口 | mdio-bus + phy-poll 5..10 | switch 内部 MDIO + phy-poll 14..16 |
| gsw_port1-4 | 启用 | 全部 disabled |
| pcie1 | 启用（10G） | 空置 |
| LED | 绿17 蓝19 红29 白20 + LAN 灯 43/44/33/34 | 状态灯 17/19/29/20 + 网口灯在 EN8811H PHY 内部（led@0 绿/led@1 琥珀，经 MDIO，Linux 驱动） |
| MAC 路径 | gdm4=LAN(eth@4), gdm2=WAN(eth@2) | 同左，兼容 |
| Zigbee / 蓝牙 / GPS | W1700K 板载 | 本移植不涉及（以 W1701K 设备实际配置为准） |

## 已完成的源码改动

板级源码已直接放进 U-Boot 标准目录（与上游按板布局一致），CI 检测到 `configs/w1701k_defconfig` 即跳过 apply patch；`ci/w1701k-port-clean.patch` 保留作历史。

1. **`configs/w1701k_defconfig`**（新建）：设 `CONFIG_DEFAULT_DEVICE_TREE="airoha/w1701k"`、`CONFIG_DEFAULT_FDT_FILE="w1701k"`、`CONFIG_ENV_SOURCE_FILE="w1701k"`，保留 `CONFIG_NET_LWIP=y`、`CONFIG_HTTPD_RECOVERY=y`、`CONFIG_BUILD_TARGET="u-boot.img"`。
2. **`dts/upstream/src/arm64/airoha/w1701k.dts`**（新建）：compatible `gemtek,w1701k` / `gemtek,w1701k-ubi`；继承 UBI2 分区，删 pcie1 与 10G gdm1 外部 PHY；W1701K 网口灯为 EN8811H PHY 内部 LED，故删 XR1710G 的 GPIO 43/44/33/34 网口灯逻辑；gdm2(phy15, 2500base-x, wan)、gdm4(phy14, 2500base-x, lan)；gsw_port1-4 disabled。
3. **`arch/arm/dts/w1701k-u-boot.dtsi`**（新建）：删 XR1710G 外部 RTL8261 mdio-bus 节点与 `PHY_POL_INVERT`；`airoha,phy-poll-start = <14>; airoha,phy-poll-end = <16>;`。
4. **`board/airoha/an7581/an7581_rfb.c`**（修改，**关键**）：`xr1710g_is_compatible()` 增加 `gemtek,w1701k` / `gemtek,w1701k-ubi` 判定——该函数控制 UBI 布局探测、factory 同步、运行时 MAC 同步、FDT MAC fixup、recovery 按键检测 5 处功能，不加则 Web 恢复不工作。
5. **`board/airoha/an7581/w1701k.env`**（新建）：内容与 `xr1710g.env` 通用（bootargs 已 `root=/dev/fit0`、分区 `ubi`），无需特殊改动。
6. **`drivers/net/airoha_eth.c`**（修改）：keep-first-stage-link 保留一级 U-Boot 已建立的 2.5G 链路，不重新初始化 EN8811H；修复 10G 路径破坏 EN8811H 链路、RX DROP 丢弃 sport `0x18` 帧、lld BSS OVERLAY、FDT fixup 掩盖布局错配、factory 卷/env 丢失等问题。
7. **`net/lwip/httpd_recovery.c`**（修改）：UBI 2.0 / 1.5 / 1.0 三布局解析与错配拒绝；`/upload/uboot` 校验与刷写；`/backup/info`、`/backup/full.bin`、`/backup/mtdN.bin` 只读备份；`/about`、`/status`。
8. **Web 页面与 fsdata**：`lib/lwip/httpd/htdocs/{backup,fail,index}.html` 中 `XR1710G` → `W1701K`；无 host cc，用 Python 复刻 makefsdata 逻辑重生成 `fsdata_xr1710g.c`（字节流验证 7 处 W1701K、0 处 XR1710G），并修掉 NUL 前缀问题。

> U-Boot 的 DTS 通过 `CONFIG_DEFAULT_DEVICE_TREE` 按路径自动查找，`<name>-u-boot.dtsi` 由 `scripts/Makefile.lib` 的 wildcard 规则自动包含，无需改任何 Makefile。

## 编译

- CI：`.github/workflows/build-w1701k.yml`（`workflow_dispatch` / push 触发），编译、打包、`verify_build.py` 校验与 artifact 上传全自动；
- 本地（可选）：准备 aarch64 交叉工具链后 `make w1701k_defconfig && make -j$(nproc)`，产物 `u-boot.bin` / `u-boot.img` / `u-boot.dtb`。

slot 镜像结构：`slot.bin = 8448 B uImage shim + 裸 FIT`，由 `ci/pack_w1701k_slot.py` 打包，最终写入 `0x600000`；裸 FIT 不单独发布。

## 刷写方式

分两类：**一级 U-Boot `ECNT>` 命令行刷写**（XMODEM / TFTPD 二选一，把 slot 载到 RAM 后擦写），或**二级 U-Boot HTTP 恢复页刷写**。

### 命令行刷写（XMODEM / TFTPD，二选一）

先把 slot 下载到 RAM `0x81800000`：

- **串口 XMODEM**：断电重启打断进 `ECNT>`，用 `loadx` 经串口把 slot 载入 RAM（无需设 IP）。
- **TFTPD 网络**：PC 开 tftpd（如 tftp64 / dnsmasq），设备网口与 PC 同网段，在 `ECNT>` 下设 IP 后下载（一级 U-Boot 默认仅 LAN 口可用）：

  ```sh
  setenv ipaddr 192.168.1.2          # 设备 IP，按你的网段改
  setenv serverip 192.168.1.100      # tftpd 服务器 IP
  tftp 0x81800000 w1701k-chainloader-slot.bin
  ```

两种方式下载到 RAM 后，都执行同样的擦写、校验与重启：

```sh
flash erase 0x600000 0x100000
flash write 0x600000 0x81800000 0x100000
cmp.b 0x600000 0x81800000 0x100000
reset
```

### HTTP 恢复页刷写

开机长按 reset 进入 `http://192.168.255.1`，`POST /upload/uboot` 上传 slot，服务端校验 magic 后擦写并自动重启。

原厂 ECNT 启动命令（已验证可用）：

```sh
setenv loadaddr 0x81800000
setenv fdt_high 0xac000000
setenv bootcmd 'flash read 0x602100 0x4000000 $loadaddr; bootm'
```

## 实测验证

移植期真机全功能实测（静态页/API、备份、刷 U-Boot、非法镜像、非法 layout、状态机恢复、U-Boot 命令行）全部通过：

| 功能 | 结果 |
| --- | --- |
| 静态页面 `/`、`index.html`、`fail.html`、`backup.html` | 200；未知 URI 正确 404 |
| `/about`、`/status`、`/ok` | 200，JSON/文本正常 |
| `/backup/info` | 返回 512 MiB flash + 6 分区表（ubi / ubi1.5 / ubi1.0 三宽度） |
| `/backup/mtd2.bin` | 备份回读与刷入的 slot 逐字节一致 |
| `/backup/full.bin` | 512 MiB 流式输出正常 |
| `/upload/uboot` | HTTP 200，擦 1 MiB + 写 1 MiB，`ok:1, error:0`，刷完自动重启 |
| 非法 U-Boot 镜像（全 0） | magic 校验拒绝，`erase_done:0, write_done:0`，一块未擦 |
| 非法 `layout`（9.9 / abc / 0 / 2.0x） | 全部拒绝，flash 无写入 |
| 连续两次错配上传 | 两次独立拒绝，失败后能立即接受新请求，状态机不卡死 |
| U-Boot 命令行 | `help`、`mtd list`、`ubi list/info/read`、`printenv`、`setenv`、`saveenv`、`boot` 全正常 |

启动验证：`detected UBI 2.0 on 'ubi'`、无 `aligned FDT fixup`、无致命错误；Linux 正常启动到 preinit，`VFS: Mounted root`，`br-lan 192.168.6.1/24`。

## 下载

Release [`w1701k_261201`](https://github.com/tenderness030/http-uboot-w1701k/releases/tag/w1701k_261201) 提供：

| 文件 | 说明 |
| --- | --- |
| `SHA256SUMS` | 校验清单 |
| `w1701k-chainloader-slot.bin` | 可刷镜像（uImage shim + FIT），写入 `0x600000` |

直链：

- https://github.com/tenderness030/http-uboot-w1701k/releases/download/w1701k_261201/SHA256SUMS
- https://github.com/tenderness030/http-uboot-w1701k/releases/download/w1701k_261201/w1701k-chainloader-slot.bin

校验：`sha256sum -c SHA256SUMS`。裸 FIT 为 slot 去掉 8448 B shim，不再单独提供。

## 已知限制

- 恢复模式**仅一个 2.5G 口可用**（默认 LAN/phy14，可用 `recovery_fport=2` 切到 WAN）；Linux 启动后两个网口均正常。dual-service 代码在 W1701K 上被 `keep-first-stage-link` gate 成死代码，且 WAN PHY 未在 U-Boot 侧加载 EN8811H MD32 固件。该 gate 与 OpenWrt 的 WAN/LAN 划分无关（后者由内核 DTS + `02_network` 决定）。
- 网口指示灯为 EN8811H PHY 内部 LED，由 Linux PHY 驱动控制；恢复态用 DTS aliases 状态灯指示。
- 非法上传返回 HTTP 200 + `fail.html`（不写 flash，UX 小瑕疵）；`UBI init error -22`、`qdma0 stop timed out` 为非致命提示，不影响恢复功能。

## 回退

重新刷入 chainloader 备份即可，方式与「刷写方式」相同：

- **命令行刷写**（XMODEM / TFTPD 二选一）：在一级 U-Boot `ECNT>` 下把备份 slot 载到 RAM `0x81800000`，再 `flash erase` / `flash write` / `cmp.b` 写回 `0x600000`；
- **HTTP 恢复页**：开机长按 reset 进 `http://192.168.255.1`，`POST /upload/uboot` 上传备份 slot。

刷 chainloader **不影响** `ubi:fit` 卷与已安装的固件系统。

## 参考

- <https://github.com/YYH2913/http-uboot> （上游 XR1710G）
- <https://github.com/hurrian/openwrt-w1700k/commit/98c3dd6b4741deca6ad2db9b5c5e40fb4b60b695> （W1700K chainloader）
- <https://github.com/ZqinKing/immortalwrt/commit/412f001> （W1701K DTS 来源）
- <https://forum.openwrt.org/t/quantum-fiber-w1701k-support/239692/23>
- <https://forum.openwrt.org/t/brightspeed-xr1710g-same-device-as-the-w1700k/247242/43>
