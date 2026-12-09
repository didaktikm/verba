# -*- coding: utf-8 -*-
"""Скачивает фото упаковок БАД по списку data/bad/images.json в knowledge-base/bad/images/.

Источники (поле source):
  yadisk_xlsx / yadisk_docx — картинка из исходных материалов VERBA на Яндекс Диске
                              (файл yd_path внутри публичной папки, член архива member);
  official                  — картинка с официального сайта бренда (url, страница товара — page).

Все картинки приводятся к JPEG, не больше 800×800, на белом фоне.
Запуск: pip install pillow && python3 tools/fetch_images.py [--force]
Обычно запускается автоматически в GitHub Actions (.github/workflows/bad-images.yml).
"""
import io, json, os, sys, urllib.parse, urllib.request, zipfile

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC_KEY = "https://disk.yandex.ru/d/WhbNdC3xf4pnMw"
UA = {"User-Agent": "Mozilla/5.0 (compatible; verba-kb-images/1.0)"}
MAX = 800


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


_zips = {}


def yadisk_member(path, member):
    if path not in _zips:
        api = ("https://cloud-api.yandex.net/v1/disk/public/resources/download?public_key="
               + urllib.parse.quote(PUBLIC_KEY, safe="") + "&path=" + urllib.parse.quote(path, safe=""))
        href = json.loads(get(api))["href"]
        _zips[path] = zipfile.ZipFile(io.BytesIO(get(href)))
    return _zips[path].read(member)


def to_jpeg(raw, dest):
    im = Image.open(io.BytesIO(raw))
    im.load()
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    im.thumbnail((MAX, MAX))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    im.save(dest, "JPEG", quality=85, optimize=True, progressive=True)


def main():
    force = "--force" in sys.argv
    items = json.load(open(os.path.join(ROOT, "data", "bad", "images.json"), encoding="utf-8"))
    ok = fail = skip = 0
    for slug, e in items.items():
        dest = os.path.join(ROOT, e["file"])
        if os.path.exists(dest) and not force:
            skip += 1
            continue
        try:
            raw = yadisk_member(e["yd_path"], e["member"]) if e["source"].startswith("yadisk") else get(e["url"])
            to_jpeg(raw, dest)
            ok += 1
            print("ok  ", slug)
        except Exception as ex:  # noqa: BLE001
            fail += 1
            print("FAIL", slug, ex)
    print(f"Готово: скачано {ok}, уже было {skip}, ошибок {fail}")


if __name__ == "__main__":
    main()
