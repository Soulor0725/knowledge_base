# -*- coding: utf-8 -*-
"""把真实人脸照片重新编码到 1000KB~1024KB 精确体积。

复用 gen_photos 的策略: 二分 quality 取 <= 目标的最大体积, 再用 COM 段补齐。
源图来自 temp/faces_src/(Unsplash 人像)。
"""
import io
import os
from PIL import Image

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(BASE, "temp", "faces_src")
OUT_DIR = os.path.join(BASE, "temp", "photos")

# (源文件, 目标KB, 输出名)
JOBS = [
    ("c1.jpg", 1000, "face_1_1000kb.jpg"),
    ("c3.jpg", 1012, "face_2_1012kb.jpg"),
    ("c4.jpg", 1024, "face_3_1024kb.jpg"),
]
MAX_DIM = 2400  # 限制最长边, 避免原图过大


def load(src: str) -> Image.Image:
    img = Image.open(os.path.join(SRC_DIR, src))
    img = img.convert("RGB")
    w, h = img.size
    if max(w, h) > MAX_DIM:
        scale = MAX_DIM / max(w, h)
        img = img.resize((round(w * scale), round(h * scale)), Image.LANCZOS)
    return img


def jpeg_bytes(img: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, subsampling=0)
    return buf.getvalue()


def pad_with_comment(data: bytes, target: int) -> bytes:
    need = target - len(data)
    if need < 0:
        raise ValueError(f"data {len(data)} > target {target}")
    if need == 0:
        return data
    if need < 4:
        raise ValueError(f"剩余 {need} 字节不足一个 COM 段头")
    chunks, remaining = [], need
    while remaining > 0:
        if remaining <= 4:
            raise ValueError(f"剩余 {remaining} 字节无法成段")
        take = min(65531, remaining - 4)
        chunks.append(b"\xFF\xFE" + (take + 2).to_bytes(2, "big") + b"\x00" * take)
        remaining -= take + 4
    return data[:2] + b"".join(chunks) + data[2:]


def build(img: Image.Image, target: int) -> bytes:
    lo, hi, best = 1, 100, None
    while lo <= hi:
        mid = (lo + hi) // 2
        data = jpeg_bytes(img, mid)
        if len(data) <= target:
            best = data
            lo = mid + 1
        else:
            hi = mid - 1
    if best is None:
        raise ValueError("质量最低仍超目标, 需缩小图片")
    gap = target - len(best)
    if gap == 0:
        return best
    if gap >= 4:
        return pad_with_comment(best, target)
    # gap 只有 1~3 字节: 降一档质量腾出空间
    q = 99
    while q >= 1:
        data = jpeg_bytes(img, q)
        if len(data) <= target and target - len(data) >= 4:
            return pad_with_comment(data, target)
        q -= 1
    raise ValueError("无法命中目标")


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for src, kb, out in JOBS:
        img = load(src)
        data = build(img, kb * 1024)
        path = os.path.join(OUT_DIR, out)
        with open(path, "wb") as f:
            f.write(data)
        # 验证可解码
        chk = Image.open(path)
        chk.load()
        print(f"{out}: {os.path.getsize(path)} bytes ({os.path.getsize(path)/1024:.2f} KB) "
              f"{chk.size} {chk.format}")


if __name__ == "__main__":
    main()
