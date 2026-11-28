#!/usr/bin/env python3
"""Build the Meta (Facebook/Instagram) commerce catalogue feed.

A sitemap is NOT a catalogue feed -- it carries page addresses and
nothing else, so Meta imports zero products from one. This writes the
real thing: facebook-catalog.csv, with the fields Meta requires.

    python tools/make-catalog-feed.py              # feed + local JPEGs
    python tools/make-catalog-feed.py --upload     # also push JPEGs to R2

Then point Commerce Manager -> Data sources at

    https://aljaloui.com/facebook-catalog.csv

Two things here are load-bearing and easy to break later:

* The feed's `id` is the product slug, which is exactly what the pixel
  sends as `content_ids` from the product pages. Meta can only tie a
  ViewContent event to a catalogue item when those two agree, and that
  link is what makes dynamic ads and retargeting work. Change one and
  you must change the other.

* `image_link` points at a JPEG, not at the .webp the site serves.
  Meta's catalogue takes JPEG and PNG; a WebP is rejected or silently
  skipped. The JPEGs are built here from the same source photos the
  share cards use.

Products are read out of index.html through make-product-pages.py, so
there is still one place where products are defined.
"""
import argparse
import csv
import importlib.util
import io
import os
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRAND = "Al Jaloui Mart"
CURRENCY = "QAR"
BUCKET = "aljalouimart-media"
R2_PREFIX = "products/v5/catalog"
CATALOG_BASE = "https://pub-75ddd09c0ee44e93be11c31762842a79.r2.dev/" + R2_PREFIX
SRC_CACHE = os.path.join(ROOT, "build", "src-photos")
OUT_IMG = os.path.join(ROOT, "build", "catalog")
FEED = os.path.join(ROOT, "facebook-catalog.csv")

# Meta reads these column names exactly; order is for humans only.
COLUMNS = ["id", "title", "description", "availability", "condition",
           "price", "link", "image_link", "brand", "product_type"]


def load_pages_module():
    """Import make-product-pages.py despite the hyphens in its name."""
    path = os.path.join(ROOT, "tools", "make-product-pages.py")
    spec = importlib.util.spec_from_file_location("mpp", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def source_photo(p):
    """The original product photo, from the local cache or from R2."""
    name = p["img"].rsplit("/", 1)[-1]
    local = os.path.join(SRC_CACHE, name)
    if not os.path.exists(local):
        os.makedirs(SRC_CACHE, exist_ok=True)
        print("  fetching %s" % name)
        with urllib.request.urlopen(p["img"]) as r:
            io.open(local, "wb").write(r.read())
    return local


def build_image(p):
    """A catalogue-ready JPEG. Square, white-backed, no text on it."""
    from PIL import Image
    os.makedirs(OUT_IMG, exist_ok=True)
    im = Image.open(source_photo(p))
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        flat = Image.new("RGB", im.size, (255, 255, 255))
        flat.paste(im, mask=im.split()[-1])
        im = flat
    else:
        im = im.convert("RGB")

    # Meta wants at least 500x500 and squares display best. The sources
    # are already square, so this only pads an odd one and never crops.
    side = max(im.width, im.height, 500)
    if (im.width, im.height) != (side, side):
        canvas = Image.new("RGB", (side, side), (255, 255, 255))
        canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        im = canvas

    out = os.path.join(OUT_IMG, p["slug"] + ".jpg")
    im.save(out, "JPEG", quality=88, optimize=True, progressive=True)
    return out


def upload(path, key):
    cmd = ["npx", "wrangler", "r2", "object", "put", "%s/%s" % (BUCKET, key),
           "--file", path, "--content-type", "image/jpeg", "--remote"]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       shell=(os.name == "nt"))
    if r.returncode != 0:
        raise SystemExit("upload failed for %s\n%s" % (key, r.stderr.strip()))
    print("  uploaded %s" % key)


def row(mod, p):
    cat = mod.CATS.get(p["cat"], {"en": "General"})
    return {
        "id": p["slug"],
        "title": p["nameEn"],
        "description": p["descEn"],
        "availability": "in stock",
        "condition": "new",
        "price": "%.2f %s" % (p["price"], CURRENCY),
        "link": "%s/p/%s" % (mod.SITE, p["slug"]),
        "image_link": "%s/%s.jpg" % (CATALOG_BASE, p["slug"]),
        "brand": BRAND,
        "product_type": cat["en"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--upload", action="store_true",
                    help="push the JPEGs to R2 as well as building them")
    args = ap.parse_args()

    mod = load_pages_module()
    rows = []
    for p in mod.PRODUCTS:
        jpg = build_image(p)
        print("%-34s %s" % (p["slug"], "%.0f KB" % (os.path.getsize(jpg) / 1024)))
        if args.upload:
            upload(jpg, "%s/%s.jpg" % (R2_PREFIX, p["slug"]))
        rows.append(row(mod, p))

    # newline="" is required or csv doubles the line endings on Windows.
    with io.open(FEED, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)

    print("\nfacebook-catalog.csv  ->  %d products" % len(rows))
    if not args.upload:
        print("images built but NOT uploaded; re-run with --upload")


if __name__ == "__main__":
    sys.exit(main())
