#!/usr/bin/env python3
"""Make small copies of images before Claude reads them. Originals are never touched.

  python shrink.py a.png b.jpg                 # long edge 1280
  python shrink.py a.png --max 900
  python shrink.py a.png --crop 1200,300,500,500   # x,y,w,h in original pixels

Prints: new path, size, approximate tokens before -> after.
"""
import argparse, hashlib, math, os, sys, tempfile
from PIL import Image, ImageOps


def tokens(w, h):
    k = min(1, 2576 / max(w, h))
    return min(4784, math.ceil(w * k / 28) * math.ceil(h * k / 28))


a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
a.add_argument("files", nargs="+")
a.add_argument("--max", type=int, default=1280)
a.add_argument("--crop", help="x,y,w,h in original pixels")
a.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "claude-shrink"))
a = a.parse_args()
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
os.makedirs(a.out, exist_ok=True)
failed = False
for f in a.files:
    try:
        im = ImageOps.exif_transpose(Image.open(f))
        before = tokens(*im.size)
        if a.crop:
            x, y, w, h = map(int, a.crop.split(","))
            im = im.crop((max(0, x), max(0, y), min(im.width, x + w), min(im.height, y + h)))
        im.thumbnail((a.max, a.max), Image.LANCZOS)
        if im.mode != "RGB":
            rgba = im.convert("RGBA")
            im = Image.new("RGB", rgba.size, "white")
            im.paste(rgba, mask=rgba.getchannel("A"))
        tag = hashlib.md5(f"{os.path.abspath(f)}|{a.crop}|{a.max}".encode()).hexdigest()[:6]
        out = os.path.join(a.out, f"{os.path.splitext(os.path.basename(f))[0]}_{tag}.jpg")
        im.save(out, quality=88)
        print(f"{out}  {im.width}x{im.height}  ~{before} -> ~{tokens(*im.size)} tokens")
    except Exception as e:
        failed = True
        print(f"FAILED {f}: {e}", file=sys.stderr)
sys.exit(failed)
