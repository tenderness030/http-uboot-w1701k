# AN7581 HTTP-Recovery U-Boot（W1701K / W1700K）

> 本仓库是 [`YYH2913/http-uboot`](https://github.com/YYH2913/http-uboot)（XR1710G）的板级移植版，
> **单一源码树同时支持 W1701K 与 W1700K**，按各自的 `*_defconfig` 编译出对应固件。
> 源码、CI 与 Release 都在本仓库。

> [!WARNING]
> **W1700K 固件未经实机测试（NOT hardware-tested）。** 它由 GitHub Action 从源码编译并校验产物结构，
> 但从未在真实 W1700K 设备上验证启动、网口、按键或刷写流程。刷入前请准备串口/TFTP 救砖手段，
> 并强烈建议先备份整片 SPI-NAND。W1701K 固件已在真机完整验证。

> [!CAUTION]
> 原厂系统默认 `bootflag=1`，开机直接进入系统、**跳过了 U-Boot chainloader 引导**，
> 因此需按[上游仓库](https://github.com/YYH2913/http-uboot)的方式先把引导环境变量设置好（见「刷写方式」）。

## 目标

把基于 U-Boot、带 Web 恢复界面的 bootloader 移植到两款 AN7581 板卡：

| 板卡 | 端口配置 | 状态 |
| --- | --- | --- |
| Gemtek / Q Fiber **W1701K** | 双 2.5G LAN 口（EN8811H 内部 PHY 14/15） | 真机实测通过 |
| Gemtek / Q Fiber **W1700K** | **双 10G（1 WAN + 1 LAN）+ 双千兆（均 LAN）** | **未经实机测试** |

两者同为 Airoha AN7581、512 MiB SPI-NAND，移植完成后具备：

- Web 恢复界面 `http://192.168.255.1`，内置 DHCP server，PC 接网线自动获址（进入方式依系统而异：第三方 OpenWrt 待 LED 亮起后长按 reset 进入；**原厂 W1701K 需先按 CAUTION 设置好 `bootcmd`，使其默认引导进 chainloader**）；
- 上传固件写 `ubi:fit`，支持 **UBI 2.0 / 1.5 / 1.0** 三种布局；
- `/backup.html` 只读备份整片 512 MiB SPI-NAND 数据区或单个 MTD 分区；
- HTTP 上传 U-Boot chainloader（`/upload/uboot`）；
- U-Boot 命令行、`mtd`/`ubi` 卷操作、环境变量 `saveenv` 均可用；
- 刷入 `w1701k-chainloader-slot.bin` / `w1700k-chainloader-slot.bin` 到 `0x600000` 即完成安装。

> 上述 Web 恢复能力（上传、备份、布局选择、镜像校验）沿用上游 http-uboot，本仓库只做板级移植；
> 上游原生功能与用法详见[上游仓库](https://github.com/YYH2913/http-uboot)。

## 依据

| 设备 | 关系 |
| --- | --- |
| XR1710G | http-uboot 原生支持。**双 10G（1 WAN + 1 LAN）+ 双千兆（均 LAN）**；10G PHY 为 RTL8261N |
| W1700K | hurrian 提供 chainloader DTS/defconfig（commit `98c3dd6`）；同为**双 10G + 双千兆**，10G PHY 换 RTL8261BE；板载 **Zigbee / 蓝牙 / GPS** |
| **W1701K** | 与 W1700K 近亲，但端口不同：**双 2.5G LAN 口**（无 10G、无千兆）；gsw_port1-4 禁用、pcie1 空置 |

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
| 端口 | **双 10G（1 WAN + 1 LAN）+ 双千兆（均 LAN）** | **双 2.5G LAN 口** |
| 外网 PHY | 10G 外部 RTL8261 @ MDIO 5/8，极性反转（W1700K 为 RTL8261BE） | 2.5G 内部 EN8811H：phy14 / phy15 |
| u-boot 恢复网口 | mdio-bus + phy-poll 5..10 | switch 内部 MDIO + phy-poll 14..16 |
| gsw_port1-4 | 启用（千兆口） | 全部 disabled |
| pcie1 | 启用（10G） | 空置 |
| 状态灯 LED | 绿17 蓝19 红29 白20 | 同左 |
| 网口 LED | XR1710G：SoC GPIO 43/44（绿）/33/34（黄）；W1700K：改用 SoC GPIO 9/10/27/28 + RTL8261 PHY 内部 led@2/3 | EN8811H PHY 内部（led@0 绿 / led@1 琥珀，经 MDIO，Linux 驱动），非 SoC GPIO |
| MAC 路径 | gdm4=LAN(eth@4), gdm2=WAN(eth@2) | 同左，兼容 |
| Zigbee / 蓝牙 / GPS | W1700K 板载 | 本移植不涉及 |

## 已完成的源码改动

板级源码已直接放进 U-Boot 标准目录（与上游按板布局一致）；两块板共用一棵源码树，各自 defconfig 选择板级文件。

**板级文件（按 defconfig 区分）**

1. **`configs/w1701k_defconfig` / `configs/w1700k_defconfig`**：`CONFIG_DEFAULT_DEVICE_TREE` / `CONFIG_DEFAULT_FDT_FILE` / `CONFIG_ENV_SOURCE_FILE` 指向各自板名；均启用 `CONFIG_NET_LWIP=y` / `CONFIG_HTTPD_RECOVERY=y`，关闭 host 端 libcrypto。
2. **`dts/upstream/src/arm64/airoha/{w1701k,w1700k}.dts`**：各自 compatible / model / UBI2 分区；W1701K 为 2.5G 路径，W1700K 为 10G 路径。
3. **`arch/arm/dts/{w1701k,w1700k}-u-boot.dtsi`**：W1701K 删外部 RTL8261、phy-poll 14..16、加 `airoha,keep-first-stage-link`；W1700K 保留 RTL8261 mdio-bus 与 phy-poll 5..10。
4. **`board/airoha/an7581/{w1701k,w1700k}.env`**：环境变量，与 `xr1710g.env` 通用。

**共享源码（运行时按 DTB compatible 区分）**

5. **`board/airoha/an7581/an7581_rfb.c`**（**关键**）：`xr1710g_is_compatible()` 同时纳入 `gemtek,w1701k` 与 `gemtek,w1700k`（含 `-ubi` 变体）——该函数控制 UBI 布局探测、factory 同步、运行时 MAC 同步、FDT MAC fixup、recovery 按键检测，不加则对应板 Web 恢复不工作。
6. **`net/lwip/httpd_recovery.c`**：链路采样 PHY 地址改为运行时按板选择（W1701K `{14,15}` / W1700K `{5,8}`），chainloader 校验文案按板显示；factory 卷保留判定已含两板；FIT 解析的 `data_pos + data_sz` 边界检查提升为 64 位、防 u32 回绕（审计 S1）。Web 恢复其余逻辑沿用上游。
7. **`lib/lwip/Makefile` + Web 页面/fsdata**：按 `CONFIG_DEFAULT_DEVICE_TREE` 选择预生成的 fsdata（`fsdata_xr1710g.c` 为 W1701K 品牌、`fsdata_w1700k.c` 为 W1700K 品牌，均为字节等长替换、结构偏移不变）；两版 HTML 源分别在 `htdocs/` 与 `htdocs-w1700k/`。

> U-Boot 的 DTS 通过 `CONFIG_DEFAULT_DEVICE_TREE` 按路径自动查找，`<name>-u-boot.dtsi` 由 `scripts/Makefile.lib` 的 wildcard 规则自动包含，无需改任何 Makefile。

## 编译

- CI：`.github/workflows/build.yml`（`workflow_dispatch` / push 触发），矩阵编译两块板，逐板打包、`verify_build.py --board` 校验、共享+板级回归断言与 artifact 上传全自动；手动触发时勾选 `publish_release` 发布一个含两板固件的 release，可用 `board` 输入只编译其中一块。
- 本地（可选）：准备 aarch64 交叉工具链后 `make w1701k_defconfig && make -j$(nproc)`（或 `w1700k_defconfig`），产物 `u-boot.bin` / `u-boot.img` / `u-boot.dtb`。

slot 镜像结构：`slot.bin = 8448 B uImage shim + 裸 FIT`，由 `ci/pack_<board>_slot.py` 打包，最终写入 `0x600000`；裸 FIT 不单独发布。

## 刷写方式

### 刷写准备

刷写前先在一级 U-Boot `ECNT>` 下设置环境变量（原厂/第三方写法相同）：

```sh
setenv loadaddr 0x81800000
setenv fdt_high 0xac000000
setenv bootcmd 'flash read 0x602100 0x4000000 $loadaddr; bootm'
saveenv
```

### 命令行刷写（XMODEM / TFTPD，二选一）

先把对应的 slot 下载到 RAM `0x81800000`：

- **串口 XMODEM**：断电重启，在 TTL 串口窗口敲回车打断进 `ECNT>`，用 `loadx` 经串口把 slot 载入 RAM（无需设 IP）。
- **TFTPD 网络**：PC 开 tftpd 并接 W1701K **背面左侧网口**（一级 ECNT 下仅此口可用），在 `ECNT>` 下设 IP 后下载：

  ```sh
  setenv ipaddr 192.168.1.2        # 按你的网段改
  setenv serverip 192.168.1.100    # tftpd 服务器地址
  tftp 0x81800000 w1701k-chainloader-slot.bin   # W1700K 换成 w1700k-chainloader-slot.bin
  ```

两种方式下载到 RAM 后，都执行同样的擦写与重启：

```sh
flash erase 0x600000 0x100000
flash write 0x600000 0x81800000 0x100000
reset
```

### HTTP 恢复页刷写

先进入恢复态（第三方系统待 LED 亮起后长按 reset；原厂 W1701K 需先按 CAUTION 设置好 `bootcmd` 使其默认引导进 chainloader），访问 `http://192.168.255.1`，`POST /upload/uboot` 上传对应 slot，上传后擦写并自动重启。

## 实测验证（仅 W1701K）

W1701K 移植期真机全功能实测（静态页/API、备份、刷 U-Boot、U-Boot 命令行）全部通过：

| 功能 | 结果 |
| --- | --- |
| 静态页面 `/`、`index.html`、`fail.html`、`backup.html` | 200；未知 URI 正确 404 |
| `/about`、`/status`、`/ok` | 200，JSON/文本正常 |
| `/backup/info` | 返回 512 MiB flash + 6 分区表（ubi / ubi1.5 / ubi1.0 三宽度） |
| `/backup/mtd2.bin` | 备份回读与刷入的 slot 逐字节一致 |
| `/backup/full.bin` | 512 MiB 流式输出正常 |
| `/upload/uboot` | HTTP 200，擦 1 MiB + 写 1 MiB，`ok:1, error:0`，刷完自动重启 |
| U-Boot 命令行 | `help`、`mtd list`、`ubi list/info/read`、`printenv`、`setenv`、`saveenv`、`boot` 全正常 |

启动验证：`detected UBI 2.0 on 'ubi'`、无 `aligned FDT fixup`、无致命错误；Linux 正常启动到 preinit，`VFS: Mounted root`，`br-lan 192.168.6.1/24`。

> **W1700K 无真机实测数据**：仅有编译与产物结构校验（CI）。

## 下载

Release 提供两块板的可刷镜像与统一校验清单（见仓库 Releases 页）：

| 文件 | 说明 | 状态 |
| --- | --- | --- |
| `w1701k-chainloader-slot.bin` | W1701K 写入 `0x600000` 的完整 slot | 真机实测 |
| `w1700k-chainloader-slot.bin` | W1700K 写入 `0x600000` 的完整 slot | **未实机测试** |
| `SHA256SUMS` | 两板镜像校验清单 | — |

校验：`sha256sum -c SHA256SUMS`。裸 FIT 为 slot 去掉 8448 B shim，不单独提供。

## 已知限制

- **W1700K 未经实机测试**：启动、网口、双 10G + 双千兆、按键、刷写流程均未在真实设备验证；仅编译与产物结构层面通过 CI 校验。
- W1701K 一级 ECNT 下**仅背面靠左的网口可用**（phy14 / GDM4 / fport4），这是硬件设定，**U-Boot 侧不可切换**；另一口 phy15 在恢复态无 link，双口实验实测无效、已从源码移除。**接线务必接背面靠左那个口。** Linux 启动后两个 2.5G 口均正常。W1700K 恢复模式同样仅一个口可用（默认 10G LAN / phy5）。
- `UBI init error -22`、`qdma0 stop timed out` 为非致命提示，不影响恢复功能。

## 回退

重新刷入对应板的 chainloader 备份即可，方式与「刷写方式」相同：

- **命令行刷写**（XMODEM / TFTPD 二选一）：在一级 U-Boot `ECNT>` 下把备份 slot 载到 RAM `0x81800000`，再 `flash erase` / `flash write` 写回 `0x600000`；
- **HTTP 恢复页**：进入恢复态（第三方系统待 LED 亮起后长按 reset；原厂 W1701K 需先按 CAUTION 设置好 `bootcmd`）后访问 `http://192.168.255.1`，`POST /upload/uboot` 上传备份 slot。

刷 chainloader **不影响** `ubi:fit` 卷与已安装的固件系统。

## 参考

- <https://github.com/YYH2913/http-uboot> （上游 XR1710G）
- <https://github.com/hurrian/openwrt-w1700k/commit/98c3dd6b4741deca6ad2db9b5c5e40fb4b60b695> （W1700K chainloader）
- <https://github.com/ZqinKing/immortalwrt/commit/412f001> （W1701K DTS 来源）
- <https://forum.openwrt.org/t/quantum-fiber-w1701k-support/239692/23>
- <https://forum.openwrt.org/t/brightspeed-xr1710g-same-device-as-the-w1700k/247242/43>
