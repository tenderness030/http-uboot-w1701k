#!/usr/bin/env python3
"""
把编译产物 u-boot.bin 封装成 W1701K chainloader slot 镜像。

结构（对齐 YYH2913 XR1710G chainloader-slot.bin，已实测解析）：
  0x0000  8448B(0x2100) legacy uImage 前缀 shim (load 0x80088000)
  0x2100  FIT(d00dfeed):
     images:
       fdt@1     控制 DTB (compatible -> airoha,w1701k-chainloader-control)
       kernel@1  FIT 内 shim (原样保留)
       uboot@1   二级 U-Boot payload  <-- 用新编译的 u-boot.bin 替换
     每个 image 有 hash@1 (sha1)
     configurations/conf@1 -> fdt@1
用法: python pack_w1701k_slot.py <原slot.bin> <新u-boot.bin> <输出.bin>
"""
import sys, struct, zlib, hashlib

BE = lambda v, n: int(v).to_bytes(n, 'big')

FDT_BEGIN_NODE, FDT_END_NODE, FDT_PROP, FDT_NOP, FDT_END = 1, 2, 3, 4, 9


def align4(n):
    return (n + 3) & ~3


def parse_fdt(buf):
    h = struct.unpack('>10I', buf[:40])
    magic, total, offdt, offstr, offrsv, ver, last, cpu, sizestr, sizedt = h
    assert magic == 0xd00dfeed, f'bad magic {magic:#x}'
    strings = buf[offstr:offstr + sizestr]

    def sname(off):
        end = strings.find(b'\0', off)
        return strings[off:end].decode('utf-8', 'replace') if end >= 0 else ''

    root = None
    stack = []
    pos, end = offdt, offdt + sizedt
    while pos < end:
        tag, = struct.unpack('>I', buf[pos:pos + 4]); pos += 4
        if tag == FDT_BEGIN_NODE:
            z = buf.find(b'\0', pos)
            name = buf[pos:z].decode('utf-8', 'replace')
            pos = align4(z + 1)
            node = [name, {}, []]
            if root is None:
                root = node
            else:
                stack[-1][2].append(node)
            stack.append(node)
        elif tag == FDT_END_NODE:
            if stack:
                stack.pop()
        elif tag == FDT_PROP:
            ln, noff = struct.unpack('>II', buf[pos:pos + 8]); pos += 8
            val = buf[pos:pos + ln]; pos = align4(pos + ln)
            if stack:
                stack[-1][1][sname(noff)] = val
        elif tag == FDT_NOP:
            pass
        elif tag == FDT_END:
            break
        else:
            raise ValueError(f'unknown FDT tag {tag:#x} at {pos-4:#x}')
    return h, root


def build_fdt(props, children):
    strtab = bytearray()
    stroff = {}

    def soff(s):
        if s not in stroff:
            stroff[s] = len(strtab)
            strtab.extend(s.encode() + b'\0')
        return stroff[s]

    def reg(node):
        for k in node[1]:
            soff(k)
        for c in node[2]:
            reg(c)

    root = ['', dict(props), list(children)]
    reg(root)

    sb = bytearray()

    def emit(node):
        sb.extend(BE(FDT_BEGIN_NODE, 4))
        sb.extend(node[0].encode() + b'\0')
        sb.extend(b'\0' * (-len(sb) % 4))
        for k, v in node[1].items():
            sb.extend(BE(FDT_PROP, 4))
            sb.extend(BE(len(v), 4))
            sb.extend(BE(stroff[k], 4))
            sb.extend(v)
            sb.extend(b'\0' * (-len(sb) % 4))
        for c in node[2]:
            emit(c)
        sb.extend(BE(FDT_END_NODE, 4))

    emit(root)
    sb.extend(BE(FDT_END, 4))

    off_rsv = 40
    off_struct = off_rsv + 16
    off_strings = off_struct + len(sb)
    total = off_strings + len(strtab)
    hdr = struct.pack('>10I', 0xd00dfeed, total, off_struct, off_strings,
                      off_rsv, 17, 16, 0, len(strtab), len(sb))
    return hdr + struct.pack('>QQ', 0, 0) + bytes(sb) + bytes(strtab)


def find_child(node, name):
    for c in node[2]:
        if c[0] == name:
            return c
    return None


def main():
    src, ubin, out = sys.argv[1], sys.argv[2], sys.argv[3]
    slot = open(src, 'rb').read()
    new_uboot = open(ubin, 'rb').read()

    # --- shim (0..0x2100): 改 image name, 重算 hcrc ---
    shim = bytearray(slot[:0x2100])
    assert shim[:4] == b'\x27\x05\x19\x56', 'shim 非 legacy uImage'
    old_name = b'XR1710G chainloader prefix shim'
    new_name = b'W1701K chainloader prefix shim'
    assert old_name in shim, '未找到 shim name'
    shim[32:32 + len(old_name)] = new_name.ljust(len(old_name), b'\0')
    shim[4:8] = b'\0\0\0\0'
    shim[4:8] = BE(zlib.crc32(shim[:64]) & 0xffffffff, 4)
    # dcrc 不变（shim 代码数据未改）

    # --- 解析 FIT, 取三个 image 的 data ---
    fit = slot[0x2100:]
    h, root = parse_fdt(fit)
    images = find_child(root, 'images')
    assert images, 'FIT 无 images 节点'
    fdt_node = find_child(images, 'fdt@1')
    kern_node = find_child(images, 'kernel@1')
    ub_node = find_child(images, 'uboot@1')
    for n in (fdt_node, kern_node, ub_node):
        assert n and 'data' in n[1], f'image 缺 data: {n[0] if n else None}'

    # 控制 DTB: compatible 改为 w1701k（等长替换以保留 DTB 结构）
    ctrl = bytearray(fdt_node[1]['data'])
    old_c = b'airoha,xr1710g-chainloader-control'
    new_c = b'airoha,w1701k-chainloader-control'
    assert old_c in ctrl, '控制 DTB compatible 未找到'
    p = ctrl.find(old_c)
    ctrl[p:p + len(old_c)] = new_c.ljust(len(old_c), b'\0')

    def mk_hash(data):
        return ['hash@1', {'algo': b'sha1\0', 'value': hashlib.sha1(data).digest()}, []]

    def renamed_props(node, data=None):
        pr = dict(node[1])
        if 'description' in pr:
            pr['description'] = pr['description'].replace(b'XR1710G', b'W1701K')
        if data is not None:
            pr['data'] = data
        return pr

    new_fdt = ['fdt@1', renamed_props(fdt_node, bytes(ctrl)), [mk_hash(bytes(ctrl))]]
    new_kern = ['kernel@1', renamed_props(kern_node), [mk_hash(kern_node[1]['data'])]]
    new_ub = ['uboot@1', renamed_props(ub_node, new_uboot), [mk_hash(new_uboot)]]
    new_images = ['images', {}, [new_fdt, new_kern, new_ub]]

    confs = find_child(root, 'configurations')
    new_confs = []
    if confs:
        for c in confs[2]:
            pr = dict(c[1])
            if 'description' in pr:
                pr['description'] = pr['description'].replace(b'XR1710G', b'W1701K')
            new_confs.append([c[0], pr, []])
    conf_node = ['configurations', {}, new_confs]

    root_props = dict(root[1])
    if 'description' in root_props:
        root_props['description'] = root_props['description'].replace(b'XR1710G', b'W1701K')

    fit_new = build_fdt(root_props, [new_images, conf_node])

    result = bytes(shim) + fit_new
    open(out, 'wb').write(result)
    print(f'写出 {out}: {len(result)} B (shim {len(shim)} + FIT {len(fit_new)})')
    print(f'原 FIT {len(fit)} B, 新 payload {len(new_uboot)} B')
    print(f'shim name: {bytes(shim[32:64]).split(bytes([0]))[0].decode()}')


if __name__ == '__main__':
    main()
