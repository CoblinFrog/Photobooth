import argparse, json
from pathlib import Path
from datetime import datetime, timezone
from booth.compositor import render_all
from booth.config import settings
from booth.uploader import SupabaseUploader

def main():
    parser=argparse.ArgumentParser();parser.add_argument("session_id");parser.add_argument("--default",default="classic");args=parser.parse_args()
    root=settings.data_dir/"sessions"/args.session_id; photos=[root/"orig"/f"{i}.jpg" for i in range(4)]
    missing=[str(p) for p in photos if not p.exists()]
    if missing: raise SystemExit("Missing local originals: "+", ".join(missing))
    rendered=render_all(photos,root/"strips",settings.template_dir,settings.jpeg_quality);uploader=SupabaseUploader();entries=[]
    for item in rendered:
        uploader.upload(f"sessions/{args.session_id}/{item['name']}.jpg",Path(item["file"]))
        entries.append({"name":item["name"],"label":item["label"],"file":f"{item['name']}.jpg"})
    manifest={"session":args.session_id,"created":datetime.now(timezone.utc).isoformat(),"default":args.default,"templates":entries}
    uploader.upload_manifest(f"sessions/{args.session_id}/manifest.json",manifest)
    print("Rebuilt and uploaded manifest and strips")
if __name__=="__main__":main()
