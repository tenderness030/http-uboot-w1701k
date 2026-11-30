# 将 YYH2913 http-uboot 移植到 Gemtek W1701K

> 本仓库是 [`YYH2913/http-uboot`](https://github.com/YYH2913/http-uboot)（XR1710G）的 **W1701K 移植版**，
> 当前版本按时间标识：**261129**（即 2026-11-29），见
> [release `w1701k_261129`](https://github.com/tenderness030/http-uboot-w1701k/releases/tag/w1701k_261129)。
> 2026-12-01 源码修复：网口灯/PHY 地址、UBI factory 卷保留、校验文案与边界（见「二次审计修复」）。

## 目标

把基于 U-Boot、带 Web 恢复界面的 bootloader 移植到
Q Fiber / Gemtek **W1701K**（Airoha AN7581，双 2.5GbE，512 MiB SPI-NAND）。移植完成后具备：

- 开机时长按reset进入 `http://192.168.255.1` Web 恢复界面，内置 DHCP server，PC 接网线自动获址；
- 上传固件写 `ubi:fit`，支持 **UBI 2.0 / 1.5 / 1.0** 三种布局校验，布局错配在**擦写之前**拒绝；
- `http://192.168.255.1/backup.html` 只读备份整片 512 MiB SPI-NAND 数据区或单个 MTD 分区；
- HTTP 上传 U-Boot chainloader（`/upload/uboot`），非法镜像被 magic 校验拒绝且不擦写 flash；
- `w1701k-chainloader-slot.bin` 写入 `0x600000` chainloader 分区即可。

## 依据

| 设备         | 关系                                                                     |
| ---------- | ---------------------------------------------------------------------- |
| XR1710G    | http-uboot 原生支持。与 W1700K 同配置，仅 10G PHY 从 RTL8261N 变 RTL8261BE、LED 引脚不同 |
| W1700K     | hurrian 提供 chainloader DTS/defconfig（commit `98c3dd6`）                 |
| **W1701K** | 与 W1700K 近亲，但只有两个 2.5G 口（无 10G、无千兆）；gsw_port1-4 禁用、pcie1 空置            |

三者 **UBI2 分区布局完全一致**，SoC 同为 AN7581，恢复逻辑通用：

```
vendor      0x00000000  0x00600000  (ro)
chainloader 0x00600000  0x00100000  (ro)
ubi         0x00700000  0x1f700000  (ubootenv/ubootenv2/uboot/fit/factory/recovery/rootfs_data)
reserved    0x01fe0000  0x00200000  (ro, BMT)
```

## 硬件差异（移植核心）

| 项           | XR1710G / W1700K                    | **W1701K**                                                  |
| ----------- | ----------------------------------- | ----------------------------------------------------------- |
| WAN/LAN     | 10G 外部 RTL8261 PHY @ MDIO 5/8，极性反转  | 2.5G 内部 PHY：LAN=phy14(reset GPIO46)、WAN=phy15(reset GPIO27) |
| u-boot 恢复网口 | mdio-bus + phy-poll 5..10           | switch 内部 MDIO + phy-poll 14..16                            |
| gsw_port1-4 | 启用                                  | 全部 disabled                                                 |
| pcie1       | 启用（10G）                             | 空置                                                          |
| LED         | 绿17 蓝19 红29 白20 + LAN 灯 43/44/33/34 | 状态灯 17/19/29/20 + 网口灯在 EN8811H PHY 内部（led@0 绿/led@1 琥珀，经 MDIO，Linux 驱动） |
| MAC 路径      | gdm4=LAN(eth@4), gdm2=WAN(eth@2)    | 同左，兼容                                                       |

## 已完成的源码改动

板级源码已直接放进 U-Boot 标准目录（与上游按板布局一致），CI 检测到
`configs/w1701k_defconfig` 即跳过 apply patch；`ci/w1701k-port-clean.patch` 保留作历史。

1. **`configs/w1701k_defconfig`**（新建）
   - `CONFIG_DEFAULT_DEVICE_TREE="airoha/w1701k"`、`CONFIG_DEFAULT_FDT_FILE="w1701k"`、
     `CONFIG_ENV_SOURCE_FILE="w1701k"`
   - 保留 `CONFIG_NET_LWIP=y`、`CONFIG_HTTPD_RECOVERY=y`、`CONFIG_BUILD_TARGET="u-boot.img"`
     
2. **`dts/upstream/src/arm64/airoha/w1701k.dts`**（新建）
   - compatible = `"gemtek,w1701k"`, `"gemtek,w1701k-ubi"`
   - UBI2 分区继承 XR1710G；删 pcie1、10G gdm1 外部 PHY；W1701K 网口灯是 PHY 内部 LED（见「二次审计修复」），故删除 XR1710G 的 GPIO 43/44/33/34 网口灯逻辑
   - gdm2(phy15, 2500base-x, wan)、gdm4(phy14, 2500base-x, lan)
   - gsw_port1-4 disabled；mdio 定义 phy14/phy15 及 reset GPIO
     
3. **`arch/arm/dts/w1701k-u-boot.dtsi`**（新建）
   - 删 XR1710G 的外部 RTL8261 mdio-bus 节点和 `PHY_POL_INVERT`
   - `airoha,phy-poll-start = <14>; airoha,phy-poll-end = <16>;`
     
4. **`board/airoha/an7581/an7581_rfb.c`**（修改，**关键**）
   - `xr1710g_is_compatible()` 增加 W1701K 判定：

     ```c
     of_machine_is_compatible("gemtek,w1701k") ||
     of_machine_is_compatible("gemtek,w1701k-ubi");
     ```

   - 该函数控制 5 处功能：UBI 布局探测、factory 同步、运行时 MAC 同步、FDT MAC fixup、
     recovery 按键检测。不加则 Web 恢复不工作。
   
5. **`board/airoha/an7581/w1701k.env`**（新建）
   - 内容与 `xr1710g.env` 通用（bootargs 已 `root=/dev/fit0`，分区 `ubi`），无需特殊改动。
     
6. **`drivers/net/airoha_eth.c`**（修改）
   - keep-first-stage-link：保留一级 U-Boot 已建立的 2.5G 链路，不重新初始化 EN8811H
   - 修复 10G 路径破坏 EN8811H 链路、RX DROP 丢弃 sport `0x18` 帧、lld BSS OVERLAY、
     FDT fixup 掩盖布局错配、factory 卷/env 丢失等问题
   
7. **`net/lwip/httpd_recovery.c`**（修改）
   - UBI 2.0 / 1.5 / 1.0 三布局解析与错配拒绝；`/upload/uboot` 校验与刷写；
     `/backup/info`、`/backup/full.bin`、`/backup/mtdN.bin` 只读备份；`/about`、`/status`
     
8. **Web 页面与 fsdata**
   - `lib/lwip/httpd/htdocs/{backup,fail,index}.html`：`XR1710G` → `W1701K`
   - 无 host cc，用 Python 复刻 makefsdata 逻辑重生成 `fsdata_xr1710g.c`
     （字节流验证 7 处 W1701K、0 处 XR1710G），并修掉 NUL 前缀问题

> U-Boot 的 DTS 通过 `CONFIG_DEFAULT_DEVICE_TREE` 按路径自动查找，`<name>-u-boot.dtsi`
> 由 `scripts/Makefile.lib` 的 wildcard 规则自动包含，无需改任何 Makefile。

## 编译

使用仓库自带的 GitHub Actions 工作流 `.github/workflows/build-w1701k.yml`
（`workflow_dispatch` / push 触发），编译、打包、`verify_build.py` 校验与 artifact 上传全自动，
产物包含 `u-boot.bin`、`u-boot.dtb` 与 `w1701k-chainloader-slot.bin`。无需本地交叉工具链。

如需本地编译（可选），准备 aarch64 交叉工具链：

```bash
make w1701k_defconfig
make -j$(nproc)
# 产物: u-boot.bin, u-boot.img, u-boot.dtb
```

> 早期移植曾用 MSYS2 + LLVM（`clang --target=aarch64-none-elf` + lld）本地编译，
> 现已由 CI 取代；本机 MSYS2 已卸载，不影响仓库构建。

### 打包成可刷 slot 镜像

XR1710G 的 `chainloader-slot.bin` 是 dual-entry 结构：

```
0x000000  8448 B  legacy uImage 前缀 shim (load 0x80088000, name "... prefix shim")
0x002100  FIT     (magic d00dfeed)，含二级 U-Boot payload + DTB + conf-uboot
```

W1701K 镜像同理：编译产出的 `u-boot.bin` + `u-boot.dtb` 打包成 FIT，再前置从
XR1710G slot.bin 提取的 8448 B shim（代码通用，仅 image name 含机型字符串，
更新 name + 重算 CRC 即可）。打包脚本：`ci/pack_w1701k_slot.py`。
最终 `w1701k-chainloader-slot.bin` 写入 `0x600000`。

关系：`slot.bin = shim(8448 B) + chainloader.itb`。

## 刷写与验证

### 刷写方式

- **串口 XMODEM**：断电重启打断进 `ECNT>`，XMODEM 传 slot 到 RAM，
  `flash erase 0x600000 0x100000` + `flash write` + `cmp.b` 校验后 `reset`。
- **TFTPD 网络刷写**：PC 侧开 tftpd（如 tftp64 / dnsmasq），设备网口连 PC 同网段，
  在 `ECNT>` 下设 IP 后用 `tftp` 把 slot 下载到 RAM，再擦写校验：
  ```sh
  setenv ipaddr 192.168.1.2          # 设备 IP，按你的网段改
  setenv serverip 192.168.1.100      # tftpd 服务器 IP
  tftp 0x81800000 w1701k-chainloader-slot.bin
  flash erase 0x600000 0x100000
  flash write 0x600000 0x81800000 0x100000
  cmp.b 0x600000 0x81800000 0x100000
  reset
  ```
  注：一级 U-Boot 默认只有 LAN 口网络可用；tftp 传输前确认链路已建立。
- **HTTP 恢复页**：`POST /upload/uboot` 上传 slot 镜像，服务端校验 magic 后擦写，
  完成后自动重启。

原厂 ECNT 启动命令（已验证可用）：

```sh
setenv loadaddr 0x81800000
setenv fdt_high 0xac000000
setenv bootcmd 'flash read 0x602100 0x4000000 $loadaddr; bootm'
```

### 全功能实测结果

| 功能 | 结果 |
| --- | --- |
| 静态页面 `/`、`index.html`、`fail.html`、`backup.html` | 200；未知 URI 正确 404 |
| `/about`、`/status`、`/ok` | 200，JSON/文本正常 |
| `/backup/info` | 返回 512 MiB flash + 6 分区表（ubi / ubi1.5 / ubi1.0 三宽度） |
| `/backup/mtd2.bin` | 前 927786 B 与刷入的 v5 slot **逐字节一致** |
| `/backup/full.bin` | 512 MiB 流式输出正常 |
| `/upload/uboot` | HTTP 200，擦 1 MiB + 写 1 MiB，`ok:1, error:0`，刷完自动重启 |
| 非法 U-Boot 镜像（全 0） | magic 校验拒绝，`erase_done:0, write_done:0` —— 一块未擦 |
| 非法 `layout`（9.9 / abc / 0 / 2.0x） | 全部拒绝，flash 无写入 |
| 连续两次错配上传 | 两次独立拒绝，失败后能立即接受新请求，状态机不卡死 |
| U-Boot 命令行 | `help`、`mtd list`、`ubi list/info/read`、`printenv`、`setenv`、`saveenv`、`boot` 全正常 |

启动验证：`detected UBI 2.0 on 'ubi'`、无 `aligned FDT fixup`、无致命错误，
Linux 正常启动到 preinit，`VFS: Mounted root`，`br-lan 192.168.6.1/24`。

## 已知限制

**U-Boot 恢复模式下仅 LAN 2.5G 口可用**。硬件本身两个口都正常：Linux 用
Airoha EN8811H 驱动 + MD32 固件 `25062302` 初始化了 `mt7530_dsa-0:0e` / `:0f` 两个 PHY，
启动后 WAN/LAN 均可使用。但一级厂商 U-Boot 只初始化了 LAN PHY（GPIO46，旧固件
`23022301`），WAN PHY（GPIO27）未初始化；二级 U-Boot 的 `airoha_eth.c` 不走标准
PHY/DSA 框架，两个口在 mt7530 switch 之后，要主动初始化双口需接通 DSA 框架 +
两个 EN8811H 驱动 + 固件加载，基本等于重写网络驱动，风险高，故按现状保留。

其它非致命提示：`UBI init error -22`、`qdma0 stop timed out` 不影响恢复功能。

关于「双 LAN 口进恢复页」：dual-service 代码虽在驱动中，但被 `keep-first-stage-link`
（`airoha_recovery_2p5g_mode()` 恒 true → `dual_service_enabled()` 恒 false）在 W1701K 上
永久 gate 成死代码，当前 release 仅一个口能进恢复页。可用环境变量 `recovery_fport=2`
切换到 WAN 口。该 gate 与 OpenWrt 的 WAN/LAN 划分无关——`wan`/`lan1` 由内核 DTS +
`02_network` 决定，恢复态网络在跳转到内核时即消亡。

## 最终交付

Release [`w1701k_261129`](https://github.com/tenderness030/http-uboot-w1701k/releases/tag/w1701k_261129)
按上游 release 规格发布三件套：

| 文件 | 大小 | 说明 |
| --- | --- | --- |
| `SHA256SUMS` | 183 B | 两个产物的 SHA-256 校验清单 |
| `w1701k-chainloader-slot.bin` | 927786 B | **可刷镜像**，MD5 `c78c49b76821f6cdc4148374efd45535` |
| `w1701k-chainloader.itb` | 919338 B | 裸 FIT（slot 去掉 8448 B shim），供 RAM 验证 |

CI 重编译产物与该 slot 仅差 8 字节，差异为 U-Boot 自动嵌入的版本串与编译时间戳
（`gd9c5c43ca933-dirty` vs `ga8a8e51fbaf3`），功能代码完全一致；release 保留经过
真机全功能测试的 w1701k-chainloader-slot.bin 。

## 二次审计修复（2026-12-01）

对全源码二次审计后修复 4 处移植遗留问题，均已固化进 master 源码并由 CI 回归检查守护：

| 编号 | 文件 / 位置 | 修复内容 |
| --- | --- | --- |
| B1 | `net/lwip/httpd_recovery.c` LED 逻辑 | 移除 XR1710G 遗留的 SoC-GPIO 网口灯（43/44/33/34，在 W1701K 上复用为 UART2，有副作用）；PHY 地址 `{9,10}` → `{14,15}`。W1701K 网口灯是 EN8811H PHY 内部 LED，恢复态指示交由 DTS aliases 状态灯 |
| B2 | `recovery_validate_uboot_slot_image()` | 错误文案 `Expected xr1710g-…` → `Expected w1701k-…` |
| B3 | 同上 | 尺寸边界 `size <= 0x2104` → `size < 0x2104`，避免恰好 0x2104 的合法镜像被误拒 |
| N1 | `recovery_preserve_ubi_volume()` | factory 卷保留判定补上 `gemtek,w1701k` / `gemtek,w1701k-ubi`，与相邻的 `recovery_ensure_preserved_ubi_volumes()` 一致 |

这些修复不改变刷写流程与安全校验（magic 双校验、UBI 布局错配拒绝仍在擦写之前），
现有 release `w1701k_261129` 产物功能不受影响；下次 CI 重编译产物将包含修复。

## 回退

- 从串口 XMODEM 或恢复页 `/upload/uboot` 重新刷入 chainloader 备份即可；
- 原厂 `ECNT>` TFTP + `flash write` 通道亦可用于写回 `0x600000`；
- 刷 chainloader **不影响** `ubi:fit` 卷与已安装的固件系统。

## 参考

- <https://github.com/YYH2913/http-uboot> （上游，release `xr1710g_261102`）
- <https://github.com/hurrian/openwrt-w1700k/commit/98c3dd6b4741deca6ad2db9b5c5e40fb4b60b695> （W1700K chainloader）
- <https://github.com/ZqinKing/immortalwrt/commit/412f001> （W1701K DTS，硬件定义来源）
- <https://forum.openwrt.org/t/quantum-fiber-w1701k-support/239692/23>
- <https://forum.openwrt.org/t/brightspeed-xr1710g-same-device-as-the-w1700k/247242/43>
