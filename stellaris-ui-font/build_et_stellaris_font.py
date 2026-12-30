"""Preserve ET interface layouts while applying Stellaris UI Font styles."""
from collections import Counter
import os
from pathlib import Path
import re
import shutil
import struct
from zipfile import ZIP_DEFLATED, ZipFile

os.chdir(Path(__file__).resolve().parent)


STEAM = Path.home() / ".steam/steam/steamapps"
ET = STEAM / "workshop/content/236850/217416366/interface"
FONT = STEAM / "workshop/content/236850/704256650/interface"
VANILLA = STEAM / "common/Europa Universalis IV/interface"
MOD = Path("et_stellaris_font_compatibility")
FIELDS = re.compile(r'^([ \t]*(?P<key>name|font|buttonFont)\s*=\s*")(?P<value>[^"\n]+)(")', re.M)

def font_fields(text):
    name = None
    for match in FIELDS.finditer(text):
        if match["key"] == "name":
            name = match["value"]
        else:
            yield name, match

def read(path):
    return path.read_bytes().decode("latin-1")

for folder in ("gfx", "interface", "localisation"):
    shutil.copytree(FONT.parent / folder, MOD / folder, dirs_exist_ok=True)
def embolden_fonts(folder):
    from PIL import Image, ImageChops

    for atlas in sorted(folder.glob("cg_*.dds")):
        metrics = atlas.with_suffix(".fnt").read_text(encoding="latin-1")
        with Image.open(atlas) as image:
            original = image.convert("RGBA")
        result = original.copy()
        for line in metrics.splitlines():
            if not line.startswith("char "):
                continue
            fields = {key: int(value) for key, value in re.findall(r"(\w+)=(-?\d+)", line)}
            x, y, w, h = (fields[key] for key in ("x", "y", "width", "height"))
            if w < 2 or h < 1:
                continue
            glyph = original.crop((x, y, x + w, y + h))
            shifted = Image.new("RGBA", glyph.size)
            shifted.paste(glyph.crop((0, 0, w - 1, h)), (1, 0))
            old_alpha = glyph.getchannel("A")
            shifted_alpha = shifted.getchannel("A").point(lambda value: round(value * 0.35))
            extension = ImageChops.subtract(shifted_alpha, old_alpha)
            added_color = extension.point(lambda value: 255 if value else 0)
            merged = Image.composite(shifted, glyph, added_color)
            merged.putalpha(ImageChops.lighter(old_alpha, shifted_alpha))
            result.paste(merged, (x, y))
        original_bytes = atlas.read_bytes()
        masks = struct.unpack_from("<4I", original_bytes, 92)
        pixels = result.tobytes()
        if masks != (0xFF, 0xFF00, 0xFF0000, 0xFF000000) or len(original_bytes) != 128 + len(pixels):
            raise ValueError(f"Unexpected DDS pixel layout: {atlas}")
        atlas.write_bytes(original_bytes[:128] + pixels)

embolden_fonts(MOD / "gfx/fonts")

out = MOD / "interface"
for path in sorted(ET.rglob("*.gui")):
    relative = path.relative_to(ET)
    font_file = FONT / relative
    if not font_file.is_file():
        continue
    font_fields_by_name = {(n, m["key"]): m["value"] for n, m in font_fields(read(font_file))
                           if n and m["value"].endswith("_Stellaris")}
    vanilla_file = VANILLA / relative
    fallback = {}
    if vanilla_file.is_file():
        for name, match in font_fields(read(vanilla_file)):
            replacement = font_fields_by_name.get((name, match["key"]))
            if replacement:
                fallback.setdefault((match["key"], match["value"]), Counter())[replacement] += 1
    text = read(path)
    edits = []
    for name, match in font_fields(text):
        replacement = font_fields_by_name.get((name, match["key"]))
        if not replacement:
            options = fallback.get((match["key"], match["value"]))
            replacement = options.most_common(1)[0][0] if options else None
        if replacement and replacement != match["value"]:
            edits.append((*match.span("value"), replacement))
    if not edits:
        continue
    for lo, hi, value in reversed(edits):
        text = text[:lo] + value + text[hi:]
    target = out / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("latin-1"))
    print(f"{relative}: {len(edits)} font fields")
descriptor = ('name="Malanchuk | ET: Stellaris UI Font"\n'
              'version="1.2"\nsupported_version="v1.37.5.0"\n'
              'dependencies={ "Extended Timeline" }\n')
descriptor = descriptor.rstrip() + '\ntags={ "Graphics" }\npicture="thumbnail.png"\n'
(MOD / "descriptor.mod").write_text(descriptor)
external = MOD.with_suffix(".mod")
external.write_text(descriptor + f'path="mod/{MOD}"\n')
with ZipFile("stellaris-ui-font.zip", "w", ZIP_DEFLATED) as archive:
    for file in [external, *sorted(MOD.rglob("*"))]:
        if file.is_file():
            archive.write(file)
