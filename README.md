# 将 YYH2913 http-uboot 移植到 Gemtek W1701K

## 目标

把 `YYH2913/http-uboot`（一个基于 U-Boot、带 Web 恢复界面的 bootloader）移植到  
Q Fiber / Gemtek **W1701K**（Airoha AN7581）。移植完成后具备：

- 断电/按键进入 `http://192.168.255.1` Web 恢复界面，可直接上传 sysupgrade.itb 写 `ubi:fit`；
- 内置 DHCP server，PC 接网线自动获址；
- `http://192.168.255.1/backup.html` 只读备份整片 512MB SPI-NAND 或单个 MTD 分区；
- 专用于 W1701K 的 `w1701k-chainloader-slot.bin`，写入 `0x600000` chainloader 分区即可。

## 依据

| 设备         | 关系                                                                     |
| ---------- | ---------------------------------------------------------------------- |
| XR1710G    | http-uboot 原生支持。与 W1700K 同配置，仅 10G PHY 从 RTL8261N 变 RTL8261BE、LED 引脚不同 |
| W1700K     | hurrian 提供 chainloader DTS/defconfig（commit `98c3dd6`）                 |
| **W1701K** | 与 W1700K 近亲，但只有两个 2.5G 口（无 10G、无千兆）；gsw_port1-4 禁用、pcie1 空置            |

三者的 **UBI2 分区布局完全一致**，SoC 同为 AN7581，恢复逻辑通用：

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
| LED         | 绿17 蓝19 红29 白20 + LAN 灯 43/44/33/34 | 绿17 蓝19 红29 白20（无独立 LAN 灯）                                  |
| MAC 路径      | gdm4=LAN(eth@4), gdm2=WAN(eth@2)    | 同左，兼容                                                       |

## 已完成的源码改动

工作目录：`w1701k-http-uboot/`（完整 U-Boot 源码树）  
patch 备份：`w1701k-http-uboot-port.patch`（`git diff --cached --binary`）

1. **`configs/w1701k_defconfig`**（新建）
   - `CONFIG_DEFAULT_DEVICE_TREE="airoha/w1701k"`
   - `CONFIG_DEFAULT_FDT_FILE="w1701k"`
   - `CONFIG_ENV_SOURCE_FILE="w1701k"`
   - 保留 `CONFIG_NET_LWIP=y`、`CONFIG_HTTPD_RECOVERY=y`、`CONFIG_BUILD_TARGET="u-boot.img"`
2. **`dts/upstream/src/arm64/airoha/w1701k.dts`**（新建）
   - compatible = `"gemtek,w1701k"`, `"gemtek,w1701k-ubi"`
   - UBI2 分区继承 XR1710G；删 pcie1、10G gdm1 外部 PHY、LAN LED
   - gdm2(phy15, 2500base-x, wan)、gdm4(phy14, 2500base-x, lan)
   - gsw_port1-4 disabled；mdio 定义 phy14/phy15 及 reset GPIO
3. **`arch/arm/dts/w1701k-u-boot.dtsi`**（新建）
   - 删 XR1710G 的外部 RTL8261 mdio-bus 节点和 PHY_POL_INVERT
   - `airoha,phy-poll-start = <14>; airoha,phy-poll-end = <16>;`
4. **`board/airoha/an7581/an7581_rfb.c`**（修改，**关键**）
   - `xr1710g_is_compatible()` 增加：
     ```c
     ```

|   |   |
| - | - |

````
 of_machine_is_compatible("gemtek,w1701k") ||
 of_machine_is_compatible("gemtek,w1701k-ubi");
 ```
````

- 该函数控制 5 处功能：UBI 布局探测、factory 同步、运行时 MAC 同步、FDT MAC fixup、recovery 按键检测。不加则 Web 恢复不工作。

1. **`board/airoha/an7581/w1701k.env`**（新建）
   - 内容与 xr1710g.env 通用（bootargs 已 `root=/dev/fit0`，分区 `ubi`），无需特殊改动。
2. **Web 页面与 fsdata**
   - `lib/lwip/httpd/htdocs/{backup,fail,index}.html`：`XR1710G` → `W1701K`
   - 无 host cc，用 Python 复刻 makefsdata 逻辑重生成 `fsdata_xr1710g.c`（字节流验证 7 处 W1701K、0 处 XR1710G）

> U-Boot 的 DTS 通过 `CONFIG_DEFAULT_DEVICE_TREE` 按路径自动查找，`<name>-u-boot.dtsi`  
> 由 `scripts/Makefile.lib:226` 的 wildcard 规则自动包含，无需改任何 Makefile。

## 编译

### 环境

本地无交叉工具链，采用 MSYS2 + LLVM（clang `--target=aarch64-none-elf` + lld）。

```bash
# MSYS2 UCRT64
cd /c/Users/tenderness030/WorkBuddy/2026-11-11-10-52-10/w1701k-http-uboot
export PATH=/ucrt64/bin:$PATH
export CROSS_COMPILE=aarch64-none-elf-
make w1701k_defconfig
make -j$(nproc)
# 产物: u-boot.bin, u-boot.img, u-boot.dtb
```

若 LLVM 路线不通，备选：winget 装 Zig（`zig.zig`），用 `zig cc --target=aarch64-freestanding-none` 作交叉编译器。

### 打包成可刷 slot 镜像

XR1710G 的 `chainloader-slot.bin` 是 dual-entry 结构：

```
0x000000  8448 B  legacy uImage 前缀 shim (load 0x80088000, name "... prefix shim")
0x002100  FIT     (magic d00dfeed)，含二级 U-Boot payload + DTB + conf-uboot
```

W1701K 镜像同理：用编译产出的 u-boot.bin + u-boot.dtb 经 `mkimage` 打包成 FIT，  
再前置从 XR1710G slot.bin 提取的 8448B shim（其代码通用，仅 image name 含机型字符串，  
更新 name + 重算 CRC 即可）。最终 `w1701k-chainloader-slot.bin` 写入 `0x600000`。

原厂 ECNT 启动命令（已验证可用）：

```sh
setenv loadaddr 0x81800000
setenv fdt_high 0xac000000
setenv bootcmd 'flash read 0x602100 0x4000000 $loadaddr; bootm'
```

## 刷写与验证（待执行）

1. **备份**：从 Linux 读回 `/dev/mtd1`（chainloader 1MB）保存到 PC。
   - 已有旧备份：`%TEMP%\w1701k_20261111_archive\mtd1_chainloader_backup.bin`（md5 `5aabeb72...`）
2. **写入**：从 Linux `reboot` → 打断进原厂 `ECNT>` → 设 `ipaddr 192.168.1.2 / serverip 192.168.1.232` →  
   TFTP push `w1701k-chainloader-slot.bin` 到 RAM → `flash erase 0x600000 0x100000` + `flash write` → CRC 校验 → `reset`
3. **验证**：
   - 串口：chainloader 启动日志、`W1701K HTTP Recovery` 字样、FIT 哈希 OK、Linux 6.18.60 正常起
   - 按住 reset 键进恢复模式，PC 设 DHCP，浏览器开 `http://192.168.255.1`
   - `/backup.html` 能读到 MTD 分区表

## 回退

- 旧 mtd1 备份（`mtd1_chainloader_backup.bin`）通过原厂 ECNT> TFTP + flash write 写回 `0x600000`。
- 原厂 TFTP push 通道此前已多次验证可用；即使 chainloader 损坏，也能从 ECNT> 恢复。
- 注意：11.14 系统的 `fit` 卷是独立的，刷 chainloader 不会影响它。

## 参考

- <https://github.com/YYH2913/http-uboot> （release `xr1710g_260805`）
- <https://github.com/YYH2913/http-uboot/releases/tag/xr1710g_260805>
- <https://github.com/hurrian/openwrt-w1700k/commit/98c3dd6> （W1700K chainloader）
- <https://github.com/ZqinKing/immortalwrt/commit/412f001> （W1701K DTS，硬件定义来源）
- <https://forum.openwrt.org/t/quantum-fiber-w1701k-support/239692/23>
- <https://forum.openwrt.org/t/brightspeed-xr1710g-same-device-as-the-w1700k/247242/43>
