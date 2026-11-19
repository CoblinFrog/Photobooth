import json
from pathlib import Path
from PIL import Image, ImageChops
from booth.compositor import render, template_dirs

def test_each_template_renders_all_four_slots(tmp_path):
    root=Path(__file__).parents[1]/"templates";photos=sorted((Path(__file__).parent/"fixtures/photos").glob("*.jpg"))
    assert len(photos)>=4
    for folder in template_dirs(root):
        out=render(folder,photos[:4],tmp_path/f"{folder.name}.jpg")
        spec=json.loads((folder/"template.json").read_text())
        with Image.open(out) as image:
            assert image.size==tuple(spec['size'])
            background=Image.new("RGB",image.size,spec.get("background","white"))
            for slot in spec["slots"]:
                crop=image.crop((slot["x"],slot["y"],slot["x"]+slot["w"],slot["y"]+slot["h"]))
                base=background.crop((slot["x"],slot["y"],slot["x"]+slot["w"],slot["y"]+slot["h"]))
                assert ImageChops.difference(crop,base).getbbox() is not None
