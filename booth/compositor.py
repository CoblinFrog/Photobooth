from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from PIL import Image, ImageOps

_RESAMPLE=Image.Resampling.LANCZOS

def load_template(template_dir: Path) -> dict:
    data=json.loads((template_dir/"template.json").read_text())
    if len(data.get("slots", [])) < 1: raise ValueError(f"Template {template_dir.name} must define at least one photo slot")
    if len(data.get("size", [])) != 2: raise ValueError(f"Template {template_dir.name} has invalid size")
    return data

def template_dirs(root: Path) -> list[Path]:
    dirs=[]
    for path in sorted(root.iterdir()):
        if path.is_dir() and (path/"template.json").exists(): load_template(path); dirs.append(path)
    return dirs

def render(template_dir: Path, photos: list[Path], out: Path, quality: int=90) -> Path:
    spec=load_template(template_dir)
    if len(photos) != len(spec["slots"]): raise ValueError(f"Template requires {len(spec['slots'])} photos")
    if spec.get("background_image"):
        with Image.open(template_dir/spec["background_image"]) as background:
            canvas=ImageOps.exif_transpose(background).convert("RGB")
            if canvas.size != tuple(spec["size"]): canvas=canvas.resize(tuple(spec["size"]),_RESAMPLE)
    else:
        canvas=Image.new("RGB", tuple(spec["size"]), spec.get("background", "white"))
    for photo, slot in zip(photos, spec["slots"]):
        with Image.open(photo) as source:
            fitted=ImageOps.fit(ImageOps.exif_transpose(source).convert("RGB"), (slot["w"],slot["h"]), method=_RESAMPLE)
            canvas.paste(fitted, (slot["x"],slot["y"]))
    overlay_name=spec.get("overlay")
    overlay_path=template_dir/overlay_name if overlay_name else None
    if overlay_path and overlay_path.is_file():
        with Image.open(overlay_path) as overlay:
            overlay=ImageOps.exif_transpose(overlay).convert("RGBA")
            if overlay.size != canvas.size: overlay=overlay.resize(canvas.size,_RESAMPLE)
            canvas=Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, "JPEG", quality=quality, optimize=True, subsampling=0)
    return out

def render_all(photos: list[Path], out_dir: Path, root: Path, quality: int=90) -> list[dict]:
    dirs=template_dirs(root); out_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=max(1,len(dirs))) as pool:
        files=list(pool.map(lambda d: render(d,photos,out_dir/f"{d.name}.jpg",quality), dirs))
    return [{"name":d.name,"label":load_template(d).get("label",d.name),"file":str(f)} for d,f in zip(dirs,files)]
