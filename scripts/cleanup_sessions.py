import argparse, datetime as dt
import httpx
from booth.config import settings

def main():
    parser=argparse.ArgumentParser(description="Delete old Supabase photobooth sessions")
    parser.add_argument("--older-than-days",type=int,required=True); args=parser.parse_args()
    if args.older_than_days<1: parser.error("--older-than-days must be positive")
    if not settings.supabase_url or not settings.service_key: parser.error("Set SUPABASE_URL and SUPABASE_SERVICE_KEY")
    headers={"Authorization":f"Bearer {settings.service_key}","apikey":settings.service_key}
    base=f"{settings.supabase_url}/storage/v1/object/list/{settings.bucket}"
    cutoff=dt.datetime.now(dt.timezone.utc)-dt.timedelta(days=args.older_than_days)
    removed=0
    with httpx.Client(timeout=30) as client:
        response=client.post(base,headers=headers,json={"prefix":"sessions","limit":1000,"offset":0,"sortBy":{"column":"name","order":"asc"}});response.raise_for_status()
        folders=[o["name"] for o in response.json() if o.get("id") is None and o.get("name")]
        for folder in folders:
            listing=client.post(base,headers=headers,json={"prefix":f"sessions/{folder}","limit":1000,"offset":0,"sortBy":{"column":"name","order":"asc"}});listing.raise_for_status()
            manifest=next((o for o in listing.json() if o.get("name")=="manifest.json"),None)
            if not manifest or not manifest.get("created_at"):continue
            created=dt.datetime.fromisoformat(manifest["created_at"].replace("Z","+00:00"))
            if created<cutoff:
                delete=client.request("DELETE",f"{settings.supabase_url}/storage/v1/object/{settings.bucket}",headers=headers,json={"prefixes":[f"sessions/{folder}/"]});delete.raise_for_status();removed+=1
    print(f"Deleted {removed} session folders")
if __name__=="__main__":main()
