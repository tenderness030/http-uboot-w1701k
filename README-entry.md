# AN7581 HTTP Recovery U-Boot

> 项目索引页：源码、CI、Release 与固件都在 [`tenderness030/http-uboot-w1701k`](https://github.com/tenderness030/http-uboot-w1701k)（[`YYH2913/http-uboot`](https://github.com/YYH2913/http-uboot) 的 AN7581 板级移植 fork）。单一源码树同时支持 W1701K 与 W1700K，这里只提供入口与下载直链。

## 适用设备

| 板卡 | 端口配置 | 状态 |
| --- | --- | --- |
| Gemtek / Q Fiber **W1701K** | Airoha AN7581，双 2.5G LAN 口，512 MiB SPI-NAND | 真机实测通过 |
| Gemtek / Q Fiber **W1700K** | Airoha AN7581，双 10G（1 WAN + 1 LAN）+ 双千兆（均 LAN），512 MiB SPI-NAND | **未经实机测试** |

两者与 XR1710G 的 UBI 分区布局一致。

## 功能

- 开机长按 reset 进入 `http://192.168.255.1` Web 恢复界面，内置 DHCP server；
- 上传固件写 `ubi:fit`，支持 **UBI 2.0 / 1.5 / 1.0** 三种布局；
- `/backup.html` 只读备份整片 SPI-NAND 数据区或单个 MTD 分区；
- `/upload/uboot` 在线刷写 chainloader；
- U-Boot 命令行、`mtd`/`ubi` 卷操作、环境变量 `saveenv` 可用。

> Web 恢复能力沿用上游 http-uboot，本 fork 只做板级移植。上游原生功能详见[上游仓库](https://github.com/YYH2913/http-uboot)。

## 实测验证

W1701K 真机全功能实测：静态页/API、整片与分区备份、`/upload/uboot` 刷写、U-Boot 命令行均通过；Linux 正常启动到 `VFS: Mounted root`（`br-lan 192.168.6.1/24`）。**W1700K 无真机实测**。详细结果见源码仓库 README。

## 下载

Release 页面：https://github.com/tenderness030/http-uboot-w1701k/releases

| 文件 | 说明 | 状态 |
| --- | --- | --- |
| `w1701k-chainloader-slot.bin` | W1701K 写入 `0x600000` 的完整 slot（uImage shim + FIT） | 真机实测 |
| `w1700k-chainloader-slot.bin` | W1700K 写入 `0x600000` 的完整 slot | **未实机测试** |
| `SHA256SUMS` | 两板镜像校验清单 | — |

下载后校验：`sha256sum -c SHA256SUMS`

## 刷写摘要

分两类：命令行刷写（XMODEM / TFTPD 二选一）或 HTTP 恢复页刷写。slot 均写入 `0x600000`。

**命令行刷写**：在一级 U-Boot `ECNT>` 下把 slot 载到 RAM `0x81800000`——串口用 `loadx` 经 XMODEM 传；网络用 TFTPD（PC 开 tftpd，设 `ipaddr`/`serverip` 后 `tftp 0x81800000 w1701k-chainloader-slot.bin`，W1700K 换成对应文件名，默认仅 LAN 口可用）。载到 RAM 后两者执行相同命令：

```sh
flash erase 0x600000 0x100000
flash write 0x600000 0x81800000 0x100000
cmp.b 0x600000 0x81800000 0x100000
reset
```

**HTTP 恢复页**：开机长按 reset 进 `http://192.168.255.1`，`POST /upload/uboot` 上传 slot，擦写并重启。详细命令见源码仓库 README。

## 已知限制

- **W1700K 未经实机测试**，刷入前请备份 SPI-NAND 并准备串口/TFTP 救砖。
- W1701K 恢复模式仅一个 2.5G 口可用（默认 phy14，可用 `recovery_fport=2` 切到 phy15）；Linux 启动后两个 2.5G LAN 口均正常。W1700K 恢复模式仅一个网口（默认 10G LAN/MDIO phy5），Linux 启动后四口均正常。
- 网口指示灯由 PHY / SoC GPIO 驱动，恢复态用 DTS aliases 状态灯指示。

## 源码与上游

- 完整源码与移植说明：`tenderness030/http-uboot-w1701k`
- 上游（XR1710G）：`YYH2913/http-uboot`
