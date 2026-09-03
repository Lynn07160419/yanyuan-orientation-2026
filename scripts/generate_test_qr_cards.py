#!/usr/bin/env python3
"""Generate printable start/finish QR cards for a local rehearsal."""

from __future__ import annotations

import argparse
import ipaddress
import sys
from pathlib import Path
from urllib.parse import urlparse

import qrcode
from PIL import Image, ImageDraw, ImageFont
from qrcode.constants import ERROR_CORRECT_Q

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from orientation.config import load_settings
from orientation.security import sign_value


CANVAS = (1800, 2400)
TEAL = "#075a50"
TEAL_DARK = "#073f39"
COPPER = "#bf8245"
INK = "#193b37"
SOFT = "#607b77"
PAPER = "#f2f7f4"
WHITE = "#ffffff"
FONT_PATH = "/System/Library/Fonts/STHeiti Medium.ttc"


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_PATH, size=size)


def centered(draw: ImageDraw.ImageDraw, text: str, y: int, typeface: ImageFont.FreeTypeFont, fill: str) -> None:
    left, top, right, bottom = draw.textbbox((0, 0), text, font=typeface)
    draw.text(((CANVAS[0] - (right - left)) / 2, y - top), text, font=typeface, fill=fill)


def qr_image(url: str) -> Image.Image:
    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_Q,
        box_size=24,
        border=4,
    )
    qr.add_data(url)
    qr.make(fit=True)
    return qr.make_image(fill_color=TEAL_DARK, back_color=WHITE).convert("RGB")


def render_card(kind: str, url: str, output: Path, base_url: str, badge: str) -> None:
    is_start = kind == "start"
    title = "测试起点码" if is_start else "测试终点码"
    action = "扫描后记录服务器起跑时间" if is_start else "扫描后检查条件并停止计时"
    guidance = (
        "登录并完成30秒规则阅读后，扫描此码开始游戏"
        if is_start
        else "必过点全部审核通过后，扫描此码完成比赛"
    )

    card = Image.new("RGB", CANVAS, PAPER)
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle((95, 85, 1705, 2315), radius=58, fill=WHITE, outline="#cce0dc", width=5)
    draw.rounded_rectangle((95, 85, 125, 2315), radius=15, fill=TEAL if is_start else COPPER)

    centered(draw, "燕园逐迹 · 手机流程测试", 180, font(54), TEAL)
    centered(draw, title, 300, font(118), TEAL_DARK)
    centered(draw, action, 465, font(48), SOFT)

    qr = qr_image(url)
    qr_left = (CANVAS[0] - qr.width) // 2
    card.paste(qr, (qr_left, 610))

    centered(draw, guidance, 1940, font(45), INK)
    draw.rounded_rectangle((470, 2055, 1330, 2155), radius=50, fill="#e1f0ec")
    centered(draw, badge, 2074, font(42), TEAL)
    centered(draw, base_url, 2215, font(34), SOFT)

    output.parent.mkdir(parents=True, exist_ok=True)
    card.save(output, "PNG", optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="生成迎新定向测试用起点与终点二维码卡片")
    parser.add_argument("base_url", help="手机可访问的测试网址，例如 http://192.168.1.10:8017")
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SystemExit("base_url 必须是完整的 http(s) 地址。")

    try:
        local_target = ipaddress.ip_address(parsed.hostname or "").is_private
    except ValueError:
        local_target = (parsed.hostname or "") in {"localhost"}
    badge = "仅供同一 Wi-Fi 下测试" if local_target else "临时 HTTPS 测试地址"

    settings = load_settings()
    for kind, filename in (("start", "测试起点码.png"), ("finish", "测试终点码.png")):
        token = sign_value(settings, kind, settings.event["id"])
        target = f"{base_url}/scan/{kind}?token={token}"
        output = args.output_dir / filename
        render_card(kind, target, output, base_url, badge)
        print(output.resolve())


if __name__ == "__main__":
    main()
