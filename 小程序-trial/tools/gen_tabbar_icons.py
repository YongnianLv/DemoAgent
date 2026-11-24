# -*- coding: utf-8 -*-
"""生成小程序底部导航图标（81x81 PNG，普通态 / 选中态各一套）。

用法：python tools/gen_tabbar_icons.py
依赖：pillow
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "miniprogram" / "assets" / "tabbar"
SIZE = 81
SCALE = 4          # 先在 4 倍画布上绘制，再缩回 81px，边缘更干净
S = SIZE * SCALE   # 324

NORMAL = (95, 107, 127, 255)    # --text-3
ACTIVE = (76, 141, 255, 255)    # --accent


def _canvas():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def _stroke(color):
    return max(2, int(S * 0.055))


def icon_home(color):
    img, d = _canvas()
    w = _stroke(color)
    # 屋顶
    d.line([(S * 0.17, S * 0.46), (S * 0.5, S * 0.18), (S * 0.83, S * 0.46)],
           fill=color, width=w, joint="curve")
    # 墙体
    d.line([(S * 0.26, S * 0.42), (S * 0.26, S * 0.82)], fill=color, width=w)
    d.line([(S * 0.74, S * 0.42), (S * 0.74, S * 0.82)], fill=color, width=w)
    d.line([(S * 0.26, S * 0.82), (S * 0.74, S * 0.82)], fill=color, width=w)
    # 门
    d.rounded_rectangle([S * 0.43, S * 0.58, S * 0.57, S * 0.82],
                        radius=int(S * 0.03), outline=color, width=int(w * 0.85))
    return img


def icon_market(color):
    img, d = _canvas()
    w = _stroke(color)
    bw = int(S * 0.13)
    # 三根 K 线：低-中-高
    bars = [(0.22, 0.30, 0.72), (0.44, 0.20, 0.58), (0.66, 0.42, 0.84)]
    for cx, top, bottom in bars:
        x = S * cx
        d.line([(x, S * top), (x, S * bottom)], fill=color, width=int(w * 0.9))
        d.rounded_rectangle([x - bw / 2, S * (top + 0.08), x + bw / 2, S * (bottom - 0.10)],
                            radius=int(S * 0.025), fill=color)
    return img


def icon_money(color):
    img, d = _canvas()
    w = _stroke(color)
    r = S * 0.33
    d.ellipse([S * 0.5 - r, S * 0.5 - r, S * 0.5 + r, S * 0.5 + r],
              outline=color, width=w)
    # ¥ 符号
    d.line([(S * 0.37, S * 0.36), (S * 0.5, S * 0.52), (S * 0.63, S * 0.36)],
           fill=color, width=w, joint="curve")
    d.line([(S * 0.5, S * 0.52), (S * 0.5, S * 0.68)], fill=color, width=w)
    d.line([(S * 0.4, S * 0.56), (S * 0.6, S * 0.56)], fill=color, width=int(w * 0.85))
    d.line([(S * 0.4, S * 0.63), (S * 0.6, S * 0.63)], fill=color, width=int(w * 0.85))
    return img


def icon_monitor(color):
    img, d = _canvas()
    w = _stroke(color)
    # 雷达同心圆
    d.arc([S * 0.16, S * 0.16, S * 0.84, S * 0.84], start=200, end=340, fill=color, width=w)
    d.arc([S * 0.29, S * 0.29, S * 0.71, S * 0.71], start=200, end=340, fill=color, width=w)
    # 指针
    d.line([(S * 0.5, S * 0.5), (S * 0.72, S * 0.3)], fill=color, width=w)
    d.ellipse([S * 0.44, S * 0.44, S * 0.56, S * 0.56], fill=color)
    # 底座
    d.line([(S * 0.24, S * 0.8), (S * 0.76, S * 0.8)], fill=color, width=w)
    return img


def icon_chat(color):
    img, d = _canvas()
    w = _stroke(color)
    d.rounded_rectangle([S * 0.16, S * 0.2, S * 0.84, S * 0.66],
                        radius=int(S * 0.16), outline=color, width=w)
    # 气泡尾巴
    d.line([(S * 0.36, S * 0.65), (S * 0.33, S * 0.82), (S * 0.53, S * 0.65)],
           fill=color, width=w, joint="curve")
    # 三个点
    for cx in (0.34, 0.5, 0.66):
        d.ellipse([S * cx - S * 0.035, S * 0.4, S * cx + S * 0.035, S * 0.47], fill=color)
    return img


ICONS = {
    "home": icon_home,
    "market": icon_market,
    "money": icon_money,
    "monitor": icon_monitor,
    "chat": icon_chat,
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in ICONS.items():
        for suffix, color in (("", NORMAL), ("-active", ACTIVE)):
            img = fn(color).resize((SIZE, SIZE), Image.LANCZOS)
            path = OUT / f"{name}{suffix}.png"
            img.save(path)
            print("written", path)


if __name__ == "__main__":
    main()
