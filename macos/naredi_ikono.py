"""Ustvari ikono aplikacije (macos/ikona.png 1024 px in macos/Trenazer.icns).
Zagon:  python macos/naredi_ikono.py   (potrebuje Pillow; ni potrebno na Macu – datoteki sta že priloženi)"""
from pathlib import Path

from PIL import Image, ImageDraw

MAPA = Path(__file__).resolve().parent
S = 1024


def ikona(polna: bool = False) -> Image.Image:
    """polna=True: kvadrat brez prosojnih robov."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / S
        gd.line([(0, y), (S, y)], fill=(int(255 - 30 * t), int(120 - 60 * t), int(44 + 10 * t), 255))
    maska = Image.new("L", (S, S), 0)
    ImageDraw.Draw(maska).rounded_rectangle([90, 90, S - 90, S - 90], radius=190, fill=255)
    if polna:
        img = grad.copy()
    else:
        img.paste(grad, (0, 0), maska)
    d = ImageDraw.Draw(img)
    w = (255, 255, 255, 255)
    for cx in (330, 694):                       # kolesi
        d.ellipse([cx - 150, 610 - 150, cx + 150, 610 + 150], outline=w, width=38)
    d.line([(330, 610), (470, 400), (640, 400), (694, 610)], fill=w, width=36, joint="curve")
    d.line([(470, 400), (560, 610), (330, 610)], fill=w, width=36, joint="curve")
    d.line([(640, 400), (610, 300), (680, 300)], fill=w, width=34)   # krmilo
    return img


if __name__ == "__main__":
    img = ikona()
    img.save(MAPA / "ikona.png")
    img.save(MAPA / "Trenazer.icns",
             sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)])
    print("ikona.png and Trenazer.icns updated")
