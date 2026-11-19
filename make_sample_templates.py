from pathlib import Path
import json
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parent/"templates"
def make(name,label,size,bg,slots):
    folder=ROOT/name; folder.mkdir(parents=True,exist_ok=True)
    overlay=Image.new("RGBA",size,(0,0,0,0)); draw=ImageDraw.Draw(overlay)
    margin=max(8,size[0]//40)
    for i,s in enumerate(slots):
        x,y,w,h=(s[k] for k in ("x","y","w","h"))
        draw.rectangle((x-2,y-2,x+w+1,y+h+1),outline=(30,30,30,255),width=4)
    data={"name":name,"label":label,"size":size,"background":bg,"slots":slots,"overlay":"overlay.png","preview":"preview.jpg"}
    (folder/"template.json").write_text(json.dumps(data,indent=2)+"\n")
    overlay.save(folder/"overlay.png")
    preview=Image.new("RGB",size,bg)
    for i,s in enumerate(slots):
        x,y,w,h=(s[k] for k in ("x","y","w","h")); color=(90+i*30,130+i*18,170-i*20)
        ImageDraw.Draw(preview).rectangle((x,y,x+w,y+h),fill=color)
        ImageDraw.Draw(preview).text((x+12,y+12),f"PHOTO {i+1}",fill="white")
    preview.save(folder/"preview.jpg",quality=82)

def main():
    make("classic","Classic",(600,1800),"#ffffff",[{"x":40,"y":40+i*430,"w":520,"h":360} for i in range(4)])
    make("grid","Modern Grid",(1200,1200),"#20242b",[{"x":60+(i%2)*550,"y":60+(i//2)*550,"w":530,"h":500} for i in range(4)])
if __name__=="__main__": main()
