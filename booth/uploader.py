import json, time
from pathlib import Path
from urllib.parse import quote
import httpx
from .config import settings

class SupabaseUploader:
    def __init__(self, url: str|None=None, key: str|None=None, bucket: str|None=None):
        self.url=(url or settings.supabase_url).rstrip("/"); self.key=key or settings.service_key; self.bucket=bucket or settings.bucket
        if not self.url or not self.key: raise RuntimeError("SUPABASE_URL and SUPABASE_SECRET_KEY (or legacy SUPABASE_SERVICE_KEY) are required")
    def _request(self, method: str, path: str, **kwargs):
        headers={"apikey":self.key,"x-upsert":"true"}
        # New Supabase secret keys are not JWTs: send them only as apikey.
        if not self.key.startswith("sb_secret_"):
            headers["Authorization"]=f"Bearer {self.key}"
        headers.update(kwargs.pop("headers",{})); last=None
        for attempt in range(3):
            try:
                with httpx.Client(timeout=45) as client:
                    response=client.request(method,f"{self.url}/storage/v1/{path}",headers=headers,**kwargs)
                    response.raise_for_status(); return response
            except Exception as exc:
                last=exc
                if attempt<2: time.sleep(2**attempt)
        raise RuntimeError(f"Supabase storage request failed: {last}")
    def upload(self, key: str, file: Path, content_type: str|None=None):
        content_type=content_type or ("application/json" if file.suffix==".json" else "image/jpeg")
        path=f"object/{quote(self.bucket,safe='')}/{quote(key,safe='/')}"
        self._request("POST",path,content=file.read_bytes(),headers={"Content-Type":content_type})
        return self.public_url(key)
    def upload_manifest(self, key: str, payload: dict):
        path=f"object/{quote(self.bucket,safe='')}/{quote(key,safe='/')}"
        self._request("POST",path,content=json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
    def public_url(self,key: str) -> str: return f"{self.url}/storage/v1/object/public/{quote(self.bucket,safe='')}/{quote(key,safe='/')}"
    def delete_prefix(self,prefix: str):
        self._request("DELETE",f"object/{quote(self.bucket,safe='')}",json={"prefixes":[prefix]})
