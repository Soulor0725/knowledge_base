# -*- coding: utf-8 -*-
"""生成 3 张大小落在 1000KB~1024KB 的照片(JPEG)。

策略:
1. 生成随机噪声图(噪声对 JPEG 压缩不友好, 便于精确控制体积);
2. 二分搜索 quality, 使体积 <= 目标且尽量接近;
3. 若仍小于目标, 在 SOI 后插入 COM 段填充, 精确补齐到目标字节数。
"""
import io
import os
import random
from PIL import Image

TARGETS_KB = [1000, 1012, 1024]
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "temp", "photos")
SIZE = (1600, 1200)  # 4:3 400万像素级, 接近证件照/业务照片场景


def make_noise_image(seed: int) -> Image.Image:
    """生成带轻微结构的随机噪声图(避免纯白噪声导致质量档位跳变过大)。"""
    rng = random.Random(seed)
    # 底色渐变 + 随机色块 + 像素级噪声
    img = Image.new("RGB", SIZE)
    px = img.load()
    w, h = SIZE
    base = (rng.randint(30, 220), rng.randint(30, 220), rng.randint(30, 220))
    for y in range(h):
        for x in range(0, w, 4):  # 4 像素一列, 加速
            r = min(255, max(0, base[0] + (x * 40 // w) - 20 + rng.randint(-25, 25)))
            g = min(255, max(0, base[1] + (y * 40 // h) - 20 + rng.randint(-25, 25)))
            b = min(255, max(0, base[2] + rng.randint(-25, 25)))
            for dx in range(4):
                if x + dx < w:
                    px[x + dx, y] = (r, g, b)
    # 随机矩形色块, 增加边缘(降低压缩率, 使体积更可控)
    for _ in range(120):
        x0, y0 = rng.randint(0, w - 60), rng.randint(0, h - 60)
        x1, y1 = x0 + rng.randint(20, 200), y0 + rng.randint(20, 200)
        color = (rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255))
        for y in range(y0, min(y1, h)):
            for x in range(x0, min(x1, w)):
                px[x, y] = color
    return img


def jpeg_bytes(img: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, subsampling=0)
    return buf.getvalue()


def pad_with_comment(data: bytes, target: int) -> bytes:
    """在 SOI(FFD8) 后插入 COM 段, 把文件精确补到 target 字节。
    COM 段: FFFE + 长度(2B, 含自身) + 数据。"""
    if len(data) > target:
        raise ValueError(f"数据 {len(data)} 已超过目标 {target}")
    # 预留 4 字节头(标记+长度), 长度字段上限 65535 -> 数据最多 65531
    need = target - len(data)
    payload_max = 65531
    chunks = []
    remaining = need
    # 每个 COM 段总开销 4 字节
    while remaining > 0:
        take = min(payload_max, remaining - 4) if remaining - 4 > 0 else 0
        if take <= 0:
            # 剩余不足 4 字节, 无法再塞一个段, 退回: 用最后一个段多带 padding 不可行,
            # 改为微调(此处理论不会发生, 因为 need>=4 时至少可塞 1 字节)
            raise ValueError(f"剩余 {remaining} 字节无法用 COM 段填充")
        chunks.append(b"\xFF\xFE" + (take + 2).to_bytes(2, "big") + b"\x00" * take)
        remaining -= take + 4
    # 若最后剩 1~3 字节, 无法成段 —— 通过重新生成微调解决(调用方处理)
    if remaining > 0:
        raise ValueError(f"填充后仍剩 {remaining} 字节")
    return data[:2] + b"".join(chunks) + data[2:]


def build(target_bytes: int, seed: int) -> bytes:
    img = make_noise_image(seed)
    # 二分 quality 找 <= target 的最大体积
    lo, hi, best = 1, 100, None
    while lo <= hi:
        mid = (lo + hi) // 2
        data = jpeg_bytes(img, mid)
        if len(data) <= target_bytes:
            best = data
            lo = mid + 1
        else:
            hi = mid - 1
    if best is None:
        raise ValueError("最低质量仍超过目标, 请缩小图片尺寸")
    # 二分出来的体积距目标可能只差几字节(<4), 此时无法插段;
    # 退而求其次: 用上一档质量再重算, 或微调像素后重试
    if target_bytes - len(best) < 4:
        # 降到上一档 quality 争取插入空间
        pass
    if target_bytes - len(best) >= 4:
        return pad_with_comment(best, target_bytes)
    # 差距太小: 加一点噪声重试(最多 5 次)
    rng = random.Random(seed + 999)
    for attempt in range(5):
        px = img.load()
        for _ in range(2000):
            px[rng.randint(0, SIZE[0] - 1), rng.randint(0, SIZE[1] - 1)] = (
                rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255))
        # 重新二分
        lo, hi, best = 1, 100, None
        while lo <= hi:
            mid = (lo + hi) // 2
            data = jpeg_bytes(img, mid)
            if len(data) <= target_bytes:
                best = data
                lo = mid + 1
            else:
                hi = mid - 1
        if best and 4 <= target_bytes - len(best) < 60000:
            return pad_with_comment(best, target_bytes)
        if best and target_bytes == len(best):
            return best
    raise ValueError("无法精确命中目标大小")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for i, kb in enumerate(TARGETS_KB, 1):
        target = kb * 1024
        data = build(target, seed=1000 + i)
        path = os.path.join(OUT_DIR, f"photo_{i}_{kb}kb.jpg")
        with open(path, "wb") as f:
            f.write(data)
        actual_kb = os.path.getsize(path) / 1024
        print(f"{path}  ->  {os.path.getsize(path)} bytes ({actual_kb:.2f} KB)")


if __name__ == "__main__":
    main()
