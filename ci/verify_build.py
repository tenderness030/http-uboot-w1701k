#!/usr/bin/env python3
"""
CI 构建产物校验（不依赖任何第三方库）：

构建阶段：
  --elf u-boot --ubin u-boot.bin --dtb dts/dt.dtb \
  --readelf aarch64-linux-gnu-readelf --dtc scripts/dtc/dtc
    * ELF 符号 __bss_start / __bss_end / _start 必须存在，且 bss 是 _start 之后的正偏移
      （本地 lld 曾把 __bss_start 算成 0x0，导致 payload 头出现负偏移、真机卡 DRAM）
    * payload 头 [3]=_bss_start_ofs / [4]=_bss_end_ofs 必须为正且落在镜像范围内
    * 打包进 U-Boot 镜像的 DTB 里 gdm1 (ethernet@1, 内部 10G fixed-link) 统一
      disabled（an7581-u-boot.dtsi 对所有板生效，避免恢复态抢占 eth0）；
      W1701K 的 gdm2/gdm4 不得残留 pcs 属性、须走 phy-handle + 2500base-x。
      注意各板主 DTS 中的 `&gdm1 { status = "okay" }` 只作用于 Linux 内核 DTB，
      不进 U-Boot DTB，故此处一律按 disabled 校验。
      （W1700K 与 XR1710G 同为双 10G（1 WAN + 1 LAN）+ 双千兆（均 LAN）；10G RTL8261：mdio phy5/8、phy-poll 5..10）

封装阶段：
  --slot w1700k-chainloader-slot.bin --ubin u-boot.bin
    * shim legacy uImage magic / hcrc / dcrc
    * FIT magic/total、三个 image 的 sha1、uboot@1 的 data 必须等于 u-boot.bin
"""
import argparse
import hashlib
import re
import struct
import subprocess
import sys
import zlib

import importlib
# 按 --board 选择对应 pack 模块（两模块共享 parse_fdt / find_child 实现）。
P = None


def fail(msg):
    print("FAIL:", msg)
    sys.exit(1)


def ok(msg):
    print("OK  :", msg)


def check_elf_and_payload(args):
    # --- ELF 符号 ---
    out = subprocess.check_output([args.readelf, "-sW", args.elf], text=True)
    syms = {}
    for line in out.splitlines():
        f = line.split()
        # Num: Value Size Type Bind Vis Ndx Name
        if len(f) >= 8 and f[7] in ("_start", "__bss_start", "__bss_end", "_end"):
            try:
                syms[f[7]] = int(f[1], 16)
            except ValueError:
                pass
    for need in ("_start", "__bss_start", "__bss_end"):
        if need not in syms:
            fail(f"ELF 缺少符号 {need}")
    base = syms["_start"]
    bs, be = syms["__bss_start"], syms["__bss_end"]
    if bs <= base or be <= bs:
        fail(f"BSS 符号异常: _start={base:#x} __bss_start={bs:#x} __bss_end={be:#x}")
    ok(f"ELF BSS: _start={base:#x} bss_start_ofs={bs-base:#x} bss_end_ofs={be-base:#x}")

    # --- payload 头 ---
    hdr = open(args.ubin, "rb").read(64)
    if len(hdr) < 64:
        fail("u-boot.bin 太短")
    # AArch64 是小端：这些 quadword 是原生 64 位立即数/地址，不是 uImage 大端头
    q = struct.unpack("<8Q", hdr)
    # start.S: [1]=_TEXT_BASE [2]=_end_ofs [3]=_bss_start_ofs [4]=_bss_end_ofs
    h_bss_start, h_bss_end = q[3], q[4]
    if h_bss_start >> 63 or h_bss_end >> 63:
        fail(f"payload 头 BSS 偏移为负(补码): {h_bss_start:#x} {h_bss_end:#x}")
    size = len(open(args.ubin, "rb").read())
    # BSS 是 NOBITS，不占文件空间，所以 bss_end 大于文件大小是正常的；
    # 只要求起点落在镜像内、区间递增、且与 ELF 符号一致。
    if not (0 < h_bss_start <= size < h_bss_end):
        fail(f"payload 头 BSS 偏移异常: {h_bss_start:#x} {h_bss_end:#x} size={size:#x}")
    if (h_bss_start, h_bss_end) != (bs - base, be - base):
        fail("payload 头 BSS 偏移与 ELF 符号不一致")
    ok(f"payload 头 BSS 偏移与 ELF 一致: {h_bss_start:#x}/{h_bss_end:#x}")

    # --- W1700K 板级支持确实编进源码 ---
    # W1700K 与 XR1710G 同为 10G 平台，网络驱动沿用上游，不改 airoha_eth.c。
    # 关键改动是 an7581_rfb.c 的 compatible 判定必须含 w1700k，否则 Web 恢复不工作。
    ubin_bytes = open(args.ubin, "rb").read()
    rfb_early = open("board/airoha/an7581/an7581_rfb.c", encoding="utf-8").read()
    want_compat = ('gemtek,w1700k' if args.board == 'w1700k' else 'gemtek,w1701k')
    if 'of_machine_is_compatible("%s")' % want_compat not in rfb_early:
        fail("an7581_rfb.c 的 xr1710g_is_compatible() 缺少 %s 判定"
             "（不加则该板 Web 恢复/UBI 探测不工作）" % want_compat)
    ok("an7581_rfb.c: 含 %s 兼容判定" % want_compat)

    # --- DTB ---
    dts = subprocess.check_output(
        [args.dtc, "-I", "dtb", "-O", "dts", "-q", args.dtb], text=True
    )
    lines = dts.splitlines()

    def node_body(name):
        for i, ln in enumerate(lines):
            if ln.strip().startswith(name + " {"):
                depth, buf = 0, []
                for x in lines[i:]:
                    buf.append(x)
                    depth += x.count("{") - x.count("}")
                    if depth == 0:
                        return "\n".join(buf)
        return None

    if args.board == "w1700k":
        # W1700K/XR1710G 双 10G（1 WAN + 1 LAN）+ 双千兆（均 LAN）：
        # 外网经外部 RTL8261 PHY (MDIO 5/8)，switch 走 phy-poll 5..10。
        # 注意：an7581-u-boot.dtsi 对所有板统一把 gdm1 (ethernet@1, 内部
        # 10G fixed-link) 设为 disabled，避免 U-Boot 恢复态抢占 eth0；
        # w1700k.dts 里的 `&gdm1 { status = "okay" }` 只作用于 Linux 内核
        # DTB，不进 U-Boot DTB。因此 U-Boot DTB 中 gdm1 必须是 disabled。
        gdm1 = node_body("ethernet@1")
        if not gdm1 or 'status = "disabled"' not in gdm1:
            fail("DTB: gdm1 (内部 10G fixed-link) 未禁用（U-Boot 统一 disable）")
        ok("DTB: gdm1 disabled (U-Boot 恢复态不抢占 eth0)")
        for n in ("ethernet-phy@5", "ethernet-phy@8"):
            body = node_body(n)
            if not body:
                fail(f"DTB: 找不到 {n} (外部 RTL8261 10G PHY)")
            ok(f"DTB: {n} 存在")
        # dtc -O dts 把十进制 cell 补零输出（<5> -> <0x05>, <10> -> <0x0a>），
        # 因此按数值解析 cell，兼容十进制 / 十六进制两种写法。
        def poll_val(name):
            m = re.search(r"airoha," + name + r" = <([^>]+)>", dts)
            return int(m.group(1), 0) if m else None
        if (poll_val("phy-poll-start"), poll_val("phy-poll-end")) != (5, 10):
            fail("DTB: switch phy-poll 窗口不是 5..10")
        ok("DTB: switch phy-poll 5..10")
    else:
        # W1701K 双 2.5G LAN：gdm2/gdm4 走 phy-handle (phy15/14,
        # 2500base-x)，gdm1/10G 禁用，&eth 带 keep-first-stage-link。
        gdm1 = node_body("ethernet@1")
        if not gdm1 or 'status = "disabled"' not in gdm1:
            fail("DTB: gdm1 (10G fixed-link) 未禁用，会抢占 eth0")
        ok("DTB: gdm1 disabled")
        for n, phy in (("ethernet@2", "phy15"), ("ethernet@4", "phy14")):
            body = node_body(n)
            if not body:
                fail(f"DTB: 找不到 {n}")
            if "pcs = " in body:
                fail(f"DTB: {n} 仍带 pcs 属性（10G PCS 路径）——删属性改动未生效")
            if "phy-handle" not in body:
                fail(f"DTB: {n} 缺 phy-handle（应指向 {phy}）")
            if "2500base-x" not in body:
                fail(f"DTB: {n} phy-mode 不是 2500base-x")
            ok(f"DTB: {n} 无 pcs / 有 phy-handle / 2500base-x")
        if "airoha,keep-first-stage-link" not in dts:
            fail("DTB: &eth 缺少 airoha,keep-first-stage-link"
                 "（w1701k-u-boot.dtsi 改动未进 DTB）")
        ok("DTB: &eth 带 airoha,keep-first-stage-link")

    # --- 发布版通用性：同一起始地址 + 按 UBI 版本的三种宽度 ---
    # YYH 上游设计：ubi / ubi1.5 / ubi1.0 都从 0x700000 开始，宽度分别
    # 439 / 473.75 / 503 MiB。恢复页按所选 layout 用对应分区重建 UBI，
    # 所以同一个 release 镜像可服务使用不同 UBI 布局的机器。
    for label, addr, size in (("ubi",          0x00700000, 0x1B700000),
                              ("ubi1.5",       0x00700000, 0x1D9C0000),
                              ("ubi1.0",       0x00700000, 0x1F700000),
                              ("reserved_bmt", 0x1BE00000, 0x04200000)):
        m = re.search(r'label\s*=\s*"' + label + r'"\s*;\s*reg\s*=\s*<([^>]+)>',
                      dts)
        if not m:
            fail(f"DTB: 找不到 {label} 分区的 reg")
        cells = [int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]+", m.group(1))]
        if len(cells) < 2 or cells[0] != addr or cells[1] != size:
            fail(f"DTB: {label} 分区 reg 应为 <{addr:#x} {size:#x}>，实际 {cells}")
        ok(f"DTB: {label} = {addr:#x}/{size:#x}（布局宽度正确）")

    # --- 一致性修复确实编进镜像（不依赖本机 env / 本机闪存状态）---
    # 策略：上传时校验固件 DTB 的 UBI 宽度，不匹配就拒绝擦写；不再在启动时
    # 篡改内核 DTB（fixup 会掩盖错误布局，导致系统"能起但网口/WiFi 坏"）。
    for s in (b"httpd: rebuilding UBI",
              b"refusing to rebuild (layout mismatch)",
              b"UBI layout mismatch: firmware DTB declares",
              b"refusing to erase/write", b"firmware layout OK",
              b"restored U-Boot env"):
        if s not in ubin_bytes:
            fail(f"u-boot.bin 缺少 {s!r}（布局校验/一致性修复未编进镜像）")
    if b"aligned FDT partition" in ubin_bytes:
        fail("u-boot.bin 仍含 'aligned FDT partition'（内核 DTB fixup 未移除）")
    ok("u-boot.bin: 含上传时布局校验/拒绝擦写/env 恢复，且无 DTB fixup")

    rec = open("net/lwip/httpd_recovery.c", encoding="utf-8").read()
    # 注意：该 printf 在 C 源码里被拆成多个字符串字面量，编译后才会拼成
    # 完整句子；这里只校验独立存在的片段（完整句子已在 u-boot.bin 校验过）。
    for needle in ("0x1b700000ULL", "(layout mismatch)",
                   "recovery_validate_firmware_layout",
                   "recovery_firmware_ubi_size", "recovery_fdt_ubi_size",
                   "env_save()", "restored U-Boot env"):
        if needle not in rec:
            fail(f"httpd_recovery.c 缺少 {needle}")
    ok("httpd_recovery.c: 固件 DTB 布局解析 / 严格硬校验 / env 恢复齐全")

    rfb = open("board/airoha/an7581/an7581_rfb.c", encoding="utf-8").read()
    if "xr1710g_fixup_fdt_ubi_parts" in rfb:
        fail("an7581_rfb.c 仍含 xr1710g_fixup_fdt_ubi_parts（应改为上传时拒绝）")
    if "recovery_validate_firmware_layout" not in rfb:
        fail("an7581_rfb.c 缺少 fixup 移除说明")
    ok("an7581_rfb.c: 内核 DTB 分区 fixup 已移除，改由上传时校验")

    # --- fsdata: 文件名终止符与 HTTP 头偏移 ---
    # fs_open() 用 strcmp(name, f->name)，name 必须 NUL 终止；而 file->data
    # 被直接当作 HTTP 响应发送，data 必须刚好指向 "HTTP/1.0 ..."。
    # 曾经数组是 "文件名 + NUL + HTTP头" 但 struct 只跳过文件名长度，
    # 导致每个响应前面多出 1~2 个 0x00，浏览器/.NET/curl 全部拒绝解析，
    # 且 backup.html 因 name 无终止符直接 404。
    fs_path = ("lib/lwip/httpd/fsdata_w1700k.c" if args.board == "w1700k"
               else "lib/lwip/httpd/fsdata_xr1710g.c")
    fsrc = open(fs_path, encoding="utf-8", newline="").read()
    for name, flen in (("data__backup_html", 12),
                       ("data__fail_html", 10),
                       ("data__index_html", 11)):
        if f"{name} + {flen + 1}," not in fsrc:
            fail(f"fsdata: {name} 的 data 偏移应为 +{flen + 1}（文件名+1个NUL）")
        if f"sizeof({name}) - {flen + 1}," not in fsrc:
            fail(f"fsdata: {name} 的 len 应减去 {flen + 1}")
        m = re.search(
            r"static const unsigned char FSDATA_ALIGN_PRE " + name +
            r"\[\] FSDATA_ALIGN_POST = \{\n/\*[^\n]*\*/\n([^\n]+)", fsrc)
        if not m:
            fail(f"fsdata: 找不到 {name} 数组首行")
        head = bytes(int(x, 16) for x in
                     re.findall(r"0x([0-9a-fA-F]{2})", m.group(1))[: flen + 6])
        if not (head[:1] == b"/" and head[flen] == 0 and
                head[flen + 1: flen + 5] == b"HTTP"):
            fail(f"fsdata: {name} 数组开头不是 文件名+NUL+HTTP 头: {head[:flen+6]!r}")
        ok(f"fsdata: {name} name 终止符 / HTTP 头偏移 OK")

    print("ALL BUILD CHECKS PASSED")


def check_slot(args):
    slot = open(args.slot, "rb").read()
    ubin = open(args.ubin, "rb").read()

    # --- shim ---
    shim = slot[:0x2100]
    if shim[:4] != b"\x27\x05\x19\x56":
        fail("slot: shim 不是 legacy uImage")
    hcrc = struct.unpack(">I", shim[4:8])[0]
    tmp = bytearray(shim[:64])
    tmp[4:8] = b"\0\0\0\0"
    if zlib.crc32(bytes(tmp)) & 0xFFFFFFFF != hcrc:
        fail("slot: shim hcrc 不匹配")
    dcrc = struct.unpack(">I", shim[24:28])[0]
    dsize = struct.unpack(">I", shim[12:16])[0]
    if zlib.crc32(shim[64:64 + dsize]) & 0xFFFFFFFF != dcrc:
        fail("slot: shim dcrc 不匹配")
    ok(f"slot: shim magic/hcrc/dcrc OK, name={bytes(shim[32:64]).split(bytes([0]))[0].decode()}")

    # --- FIT ---
    fit = slot[0x2100:]
    h, root = P.parse_fdt(fit)
    total = h[1]
    if total != len(fit):
        fail(f"slot: FIT total={total} 但实际 {len(fit)}")
    images = P.find_child(root, "images")
    if not images:
        fail("slot: FIT 无 images 节点")
    expected = {"fdt@1", "kernel@1", "uboot@1"}
    found = {c[0] for c in images[2]}
    if not expected <= found:
        fail(f"slot: FIT images 不全: {found}")

    for c in images[2]:
        name = c[0]
        data = c[1].get("data")
        if data is None:
            fail(f"slot: {name} 无 data")
        hashnode = P.find_child(c, "hash@1")
        if not hashnode:
            fail(f"slot: {name} 无 hash@1")
        algo = hashnode[1].get("algo", b"").rstrip(b"\0").decode()
        val = hashnode[1].get("value")
        if algo == "sha1":
            got = hashlib.sha1(data).digest()
        elif algo in ("sha256", "sha2"):
            got = hashlib.sha256(data).digest()
        else:
            fail(f"slot: {name} 未知 hash algo {algo}")
        if val != got:
            fail(f"slot: {name} {algo} 不匹配")
        ok(f"slot: {name} {algo} OK ({len(data)} B)")

        if name == "uboot@1":
            if data != ubin:
                fail("slot: uboot@1 的 data 与 u-boot.bin 不一致")
            ok("slot: uboot@1 data == u-boot.bin")

    ctrl = P.find_child(images, "fdt@1")[1]["data"]
    want = args.board.encode()
    if want not in ctrl:
        fail(f"slot: 控制 DTB 未改成 {args.board}")
    ok(f"slot: 控制 DTB compatible = airoha,{args.board}-chainloader-control")
    print("ALL SLOT CHECKS PASSED")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--elf")
    ap.add_argument("--ubin")
    ap.add_argument("--dtb")
    ap.add_argument("--slot")
    ap.add_argument("--readelf", default="aarch64-linux-gnu-readelf")
    ap.add_argument("--dtc", default="scripts/dtc/dtc")
    ap.add_argument("--board", choices=("w1701k", "w1700k"), required=True,
                    help="target board (selects pack module / fsdata / DTB checks)")
    a = ap.parse_args()
    global P
    P = importlib.import_module("pack_%s_slot" % a.board)
    if a.slot:
        if not a.ubin:
            fail("--slot 需要同时给 --ubin")
        check_slot(a)
    else:
        for k in ("elf", "ubin", "dtb"):
            if not getattr(a, k):
                fail(f"构建校验需要 --{k}")
        check_elf_and_payload(a)


if __name__ == "__main__":
    main()
