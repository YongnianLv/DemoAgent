# -*- coding: utf-8 -*-
"""生成 PWA / iOS 全套图标与启动画面（渐变背景 + 上升K线 + 放大镜，深色金融风）。

产出（全部落在 static/ 下）：
1. icon-192.png / icon-512.png                  → manifest icons，purpose="any"（圆角 + 边框）
2. icon-maskable-192.png / -512.png             → manifest icons，purpose="maskable"（全幅 + 安全区图形）
3. apple-touch-icon-152/167/180.png             → iOS「添加到主屏幕」桌面图标
   （iOS 会自行加圆角遮罩，故必须全幅方块、不透明、不留边）
4. splash/apple-splash-<W>x<H>.png              → iOS 启动画面（Splash Screens）
   iOS 不会像 Android 那样自动从 manifest 生成启动图，必须按设备分辨率逐个提供，
   否则点开主屏图标时会先闪一帧白屏。这里用扁平深色底 + 居中图标 + 应用名，
   既与 theme_color 一致，PNG 又因大片纯色而体积极小。

说明：maskable 图标必须是全幅方形底、核心图形落在中心约 80% 的安全圆内，
否则 Android 在圆形/方形裁切时会切掉边角（旧版把同一张圆角图同时声明为
any+maskable，实际会被裁坏）。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

BASE = Path(__file__).resolve().parent / "static"
SPLASH_DIR = BASE / "splash"

# 主题色（与 static/v3/styles/tokens.css 的 --bg 深色主题保持一致）
BG_TOP = (11, 14, 24)
BG_BOTTOM = (30, 22, 45)
FLAT_BG = (11, 14, 24)          # 与 manifest theme_color / background_color 一致
BORDER = (59, 130, 246, 120)
UP = (244, 63, 94, 255)         # 红涨
DOWN = (16, 185, 129, 255)      # 绿跌
LINE = (96, 165, 250, 255)
WHITE = (240, 246, 252, 255)
TITLE_FG = (240, 246, 252, 255)
SUB_FG = (125, 133, 144, 255)

APP_TITLE = "游龙 Agent"
APP_SUB = "股票 AI 助手"

# 常见 iPhone / iPad 竖屏逻辑分辨率 + 像素比；启动图按 逻辑尺寸 × dpr 生成
SPLASHES = [
    (430, 932, 3),    # iPhone 15/16 Pro Max
    (393, 852, 3),    # iPhone 15/16 Pro、14 Pro
    (428, 926, 3),    # iPhone 14 Plus、13/12 Pro Max
    (390, 844, 3),    # iPhone 14 / 13 / 12
    (375, 812, 3),    # iPhone X / XS / 11 Pro / 13 mini
    (414, 896, 3),    # iPhone XS Max / 11 Pro Max
    (414, 896, 2),    # iPhone XR / 11
    (375, 667, 2),    # iPhone SE 2/3、8、7
    (414, 736, 3),    # iPhone 8 Plus / 6s Plus
    (1024, 1366, 2),  # iPad Pro 12.9"
    (834, 1194, 2),   # iPad Pro 11"
    (820, 1180, 2),   # iPad Air 10.9" / iPad 10.9"
    (744, 1133, 2),   # iPad mini 6
    (810, 1080, 2),   # iPad 10.2" / 9.7"
    (768, 1024, 2),   # iPad 9.7" / mini
]

# 横屏启动画面（宽 > 高）：iOS 按 orientation: landscape 匹配，缺横屏图时会
# 拉伸竖屏图导致变形或回退空白。逻辑尺寸为横屏时的宽、高。
SPLASHES_LANDSCAPE = [
    (932, 430, 3),    # iPhone 15/16 Pro Max 横屏
    (852, 393, 3),    # iPhone 15/16 Pro、14 Pro 横屏
    (926, 428, 3),    # iPhone 14 Plus、13/12 Pro Max 横屏
    (844, 390, 3),    # iPhone 14 / 13 / 12 横屏
    (812, 375, 3),    # iPhone X / XS / 11 Pro / 13 mini 横屏
    (896, 414, 3),    # iPhone XS Max / 11 Pro Max 横屏
    (896, 414, 2),    # iPhone XR / 11 横屏
    (667, 375, 2),    # iPhone SE 2/3、8、7 横屏
    (736, 414, 3),    # iPhone 8 Plus / 6s Plus 横屏
    (1366, 1024, 2),  # iPad Pro 12.9" 横屏
    (1194, 834, 2),   # iPad Pro 11" 横屏
    (1180, 820, 2),   # iPad Air 10.9" 横屏
    (1133, 744, 2),   # iPad mini 6 横屏
    (1080, 810, 2),   # iPad 10.2" 横屏
    (1024, 768, 2),   # iPad 9.7" 横屏
]


def _font(size: int) -> ImageFont.FreeTypeFont | None:
    """尽量加载微软雅黑；失败则返回 None（调用方跳过文字）。"""
    for name in ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "Deng.ttf"):
        p = Path(r"C:\Windows\Fonts") / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                continue
    return None


def _gradient_rows(img: Image.Image, d: ImageDraw.ImageDraw, box: tuple[int, int, int, int]) -> None:
    """在 box 内画自上而下的深蓝→深紫渐变。"""
    x0, y0, x1, y1 = box
    h = max(1, y1 - y0)
    for i in range(h):
        t = i / h
        r = int(BG_TOP[0] + (BG_BOTTOM[0] - BG_TOP[0]) * t)
        g = int(BG_TOP[1] + (BG_BOTTOM[1] - BG_TOP[1]) * t)
        b = int(BG_TOP[2] + (BG_BOTTOM[2] - BG_TOP[2]) * t)
        d.line([(x0, y0 + i), (x1, y0 + i)], fill=(r, g, b, 255))


def _draw_art(d: ImageDraw.ImageDraw, size: float, off: float) -> None:
    """在 [off, off+size] 的方形区域内画 K 线 + 放大镜（坐标全部按 size 归一化）。"""
    bar_w = size * 0.09
    w_thin = max(2, int(size / 50))
    w_bold = max(3, int(size / 40))

    bars = [
        (0.16, 0.72, 0.80, DOWN),
        (0.38, 0.55, 0.72, UP),
        (0.60, 0.38, 0.62, UP),
    ]
    for fx, fy0, fy1, color in bars:
        x0 = off + fx * size
        y0 = off + fy0 * size
        y1 = off + fy1 * size
        d.rectangle([x0, y0, x0 + bar_w, y1], fill=color)
        cx = x0 + bar_w / 2
        d.line([(cx, y0 - size * 0.06), (cx, y1)], fill=color, width=w_thin)

    pts = [
        (off + (0.16 + 0.045) * size, off + 0.80 * size),
        (off + (0.38 + 0.045) * size, off + 0.72 * size),
        (off + (0.60 + 0.045) * size, off + 0.55 * size),
        (off + 0.86 * size, off + 0.38 * size),
    ]
    d.line(pts, fill=LINE, width=w_bold)

    mx = off + 0.74 * size
    my = off + 0.30 * size
    mr = size * 0.14
    d.ellipse([mx - mr, my - mr, mx + mr, my + mr], outline=WHITE, width=w_thin)
    d.line([(mx + mr * 0.72, my + mr * 0.72), (mx + mr * 1.25, my + mr * 1.25)], fill=WHITE, width=w_bold)


def render_icon(size: int, style: str = "rounded") -> Image.Image:
    """渲染一张图标。

    style:
      - "rounded"  : 圆角 + 边框（manifest purpose="any"、启动画面里的 logo 块）
      - "maskable" : 全幅方形底 + 图形缩到 72%（manifest purpose="maskable"）
      - "square"   : 全幅方形底 + 图形 78%（iOS apple-touch-icon，不透明、无圆角、无留边）
    """
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    if style == "maskable":
        _gradient_rows(img, d, (0, 0, size - 1, size - 1))
        art = size * 0.72
        _draw_art(d, art, (size - art) / 2)
    elif style == "square":
        _gradient_rows(img, d, (0, 0, size - 1, size - 1))
        art = size * 0.78
        _draw_art(d, art, (size - art) / 2)
    else:  # rounded
        # 先在独立图层铺满渐变，再用圆角矩形做 alpha 遮罩 → 真正裁掉四角
        radius = size * 0.22
        grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        _gradient_rows(grad, ImageDraw.Draw(grad), (0, 0, size - 1, size - 1))
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
        img = grad
        img.putalpha(mask)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, outline=BORDER, width=max(2, size // 60))
        _draw_art(d, size, 0)
    return img


def make_icon(size: int, path: Path, maskable: bool = False) -> None:
    style = "maskable" if maskable else "rounded"
    path.parent.mkdir(parents=True, exist_ok=True)
    img = render_icon(size, style)
    # 去 alpha：manifest 图标统一铺深色底输出 RGB，避免 iOS 或部分平台
    # 把透明圆角填成黑底（rounded 样式的四角是透明，直接存 PNG 会带 alpha 通道）
    bg = Image.new("RGB", (size, size), FLAT_BG)
    bg.paste(img, (0, 0), img)
    bg.save(path, "PNG")
    print(f"生成 {path.name} ({size}x{size}{' maskable' if maskable else ''})")


def make_apple_touch(size: int, path: Path) -> None:
    """iOS 桌面图标：全幅方块 + 不透明（iOS 自行加圆角遮罩）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = render_icon(size, "square").convert("RGB")   # 去 alpha，避免 iOS 把透明填黑
    img.save(path, "PNG")
    print(f"生成 {path.name} ({size}x{size} apple-touch)")


def make_splash(css_w: int, css_h: int, dpr: int, path: Path) -> tuple[int, int]:
    """生成一张 iOS 启动画面：扁平深色底 + 居中圆角 logo + 应用名。"""
    W, H = css_w * dpr, css_h * dpr
    img = Image.new("RGB", (W, H), FLAT_BG)

    tile = int(round(160 * dpr))            # logo 逻辑边长 160pt
    logo = render_icon(tile, "rounded")
    lx = (W - tile) // 2
    # logo 略高于垂直中心，给下方文字留位
    ly = int(H * 0.5 - tile * 0.72)
    img.paste(logo, (lx, ly), logo)

    d = ImageDraw.Draw(img)
    f_title = _font(int(round(28 * dpr)))
    f_sub = _font(int(round(15 * dpr)))
    if f_title is not None:
        tw = d.textlength(APP_TITLE, font=f_title)
        d.text(((W - tw) / 2, ly + tile + int(30 * dpr)), APP_TITLE, font=f_title, fill=TITLE_FG)
    if f_sub is not None:
        sw = d.textlength(APP_SUB, font=f_sub)
        d.text(((W - sw) / 2, ly + tile + int(70 * dpr)), APP_SUB, font=f_sub, fill=SUB_FG)

    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG", optimize=True)
    return W, H


def main() -> None:
    # 仅在实际执行时重设 stdout（避免被 import 时顺带包装，导致与调用方重复包装）
    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

    # 1) manifest 图标
    make_icon(192, BASE / "icon-192.png")
    make_icon(512, BASE / "icon-512.png")
    make_icon(192, BASE / "icon-maskable-192.png", maskable=True)
    make_icon(512, BASE / "icon-maskable-512.png", maskable=True)

    # 2) iOS 桌面图标
    for s in (152, 167, 180):
        make_apple_touch(s, BASE / f"apple-touch-icon-{s}.png")

    # 3) iOS 启动画面（竖屏 + 横屏）
    total = 0
    n = 0
    for css_w, css_h, dpr in SPLASHES + SPLASHES_LANDSCAPE:
        p = SPLASH_DIR / f"apple-splash-{css_w * dpr}x{css_h * dpr}.png"
        W, H = make_splash(css_w, css_h, dpr, p)
        total += p.stat().st_size
        n += 1
        print(f"生成 {p.name} ({W}x{H})")
    print(f"启动画面 {n} 张，合计 {total / 1024:.0f} KB")
    print("完成")


if __name__ == "__main__":
    main()
