#!/usr/bin/env bash
# 手动生成 w1701k.dtb（绕过 make 的 upstream DTS 规则问题）
# 完全复现 U-Boot scripts/Makefile.lib 的 cmd_dtc 流程
set -e
export PATH=/c/Users/tenderness030/WorkBuddy/2026-11-11-10-52-10/toolchain/bin:/usr/bin:/ucrt64/bin:/bin:$PATH
cd /c/Users/tenderness030/WorkBuddy/2026-11-11-10-52-10/w1701k-http-uboot

WORK=/c/Users/tenderness030/WorkBuddy/2026-11-11-10-52-10/dtb_work
rm -rf "$WORK" && mkdir -p "$WORK"

SRC=dts/upstream/src/arm64/airoha/w1701k.dts
OUT=dts/upstream/src/arm64/airoha/w1701k.dtb

# 1) 拼接 DTS + U-Boot 专用 dtsi include（U-Boot 自动包含机制）
cp "$SRC" "$WORK/pre.dts"
echo '#include "w1701k-u-boot.dtsi"' >> "$WORK/pre.dts"

# 2) cpp 预处理（完整的 include 路径，与 dtc_cpp_flags 一致）
gcc -E -nostdinc \
  -I dts/upstream/src/arm64/airoha \
  -I arch/arm/dts -I arch/arm/dts/include \
  -I include -I dts/upstream/include -I dts/upstream/src/arm64 \
  -undef -D__DTS__ -x assembler-with-cpp \
  -o "$WORK/parsed.dts" "$WORK/pre.dts"

echo "cpp OK: $(wc -l < "$WORK/parsed.dts") lines"
echo "label 检查:"
grep -nE "snfi:|switch:|gdm2:|gdm4:|mdio:" "$WORK/parsed.dts" | head -10 || true

# 3) dtc 编译
scripts/dtc/dtc -O dtb -b 0 \
  -i dts/upstream/src/arm64/airoha -i arch/arm/dts \
  -Wno-unit_address_vs_reg -Wno-unit_address_format \
  -Wno-avoid_unnecessary_addr_size -Wno-alias_paths \
  -Wno-graph_child_address -Wno-simple_bus_reg -Wno-unique_unit_address \
  -o "$OUT" "$WORK/parsed.dts"

echo "DTB 生成成功: $OUT"
ls -la "$OUT"
