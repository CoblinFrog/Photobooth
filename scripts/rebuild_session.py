import argparse, json
from pathlib import Path
from datetime import datetime, timezone
from booth.compositor import render, template_dirs, load_template
from booth.config import settings
from booth.uploader import SupabaseUploader

def main():
    parser=argparse.ArgumentParser();parser.add_argument("session_id");parser.add_argument("--template",default="classic");args=parser.parse_args()
    root=settings.data_dir/"sessions"/args.session_id; photos=[root/"orig"/f"{i}.jpg" for i in range(4)]
    missing=[str(p) for p in photos if not p.exists()]
    if missing: raise SystemExit("Missing local originals: "+", ".join(missing))
    template_dir=next((p for p in template_dirs(settings.template_dir) if p.name==args.template),None)
    if template_dir is None: raise SystemExit(f"Unknown template: {args.template}")
    file=render(template_dir,photos,root/"strips"/f"{args.template}.jpg",settings.jpeg_quality);uploader=SupabaseUploader()
    uploader.upload(f"sessions/{args.session_id}/{args.template}.jpg",file)
    entries=[{"name":args.template,"label":load_template(template_dir).get("label",args.template),"file":f"{args.template}.jpg"}]
    manifest={"session":args.session_id,"created":datetime.now(timezone.utc).isoformat(),"default":args.template,"templates":entries}
    uploader.upload_manifest(f"sessions/{args.session_id}/manifest.json",manifest)
    print("Rebuilt and uploaded manifest and strips")
if __name__=="__main__":main()
