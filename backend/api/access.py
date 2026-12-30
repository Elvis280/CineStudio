"""Optional single-user access gate for local/behind-TLS deployments.

No credentials are provisioned automatically. Configure a strong environment
token; no account or billing system is introduced. Public multi-tenant hosting
requires actual identity and authorization infrastructure.
"""
from __future__ import annotations
import hashlib,hmac,secrets,time
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel,Field

COOKIE="reposketch_session"
TTL=12*60*60

class Login(BaseModel):
    token: str=Field(min_length=1,max_length=512)

def install_access_gate(app:FastAPI, *, token:str|None, secure:bool=False)->None:
    if token and len(token)<24:
        raise ValueError("REPOSKETCH_ACCESS_TOKEN must have at least 24 characters.")
    def sign(payload:str)->str:
        return hmac.new((token or "").encode(),payload.encode(),hashlib.sha256).hexdigest()
    def valid(request:Request)->bool:
        if not token:
            return True
        auth=request.headers.get("Authorization","")
        if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].encode(),token.encode()):
            return True
        cookie=request.cookies.get(COOKIE,"")
        try:
            expiry,nonce,signature=cookie.split(".")
            payload=f"{expiry}.{nonce}"
            return int(expiry)>int(time.time()) and hmac.compare_digest(signature,sign(payload))
        except (ValueError,TypeError):
            return False
    @app.middleware("http")
    async def gate(request:Request,call_next):
        if request.url.path.startswith("/api/") and request.url.path!="/api/session":
            if token and not valid(request):
                return JSONResponse({"detail":"Authentication required."},status_code=401)
            # Prevent cross-origin mutations using an ambient browser session.
            if request.method not in {"GET","HEAD","OPTIONS"}:
                fetch_site=request.headers.get("sec-fetch-site")
                if fetch_site=="cross-site":
                    return JSONResponse({"detail":"Cross-site mutation refused."},status_code=403)
        return await call_next(request)
    @app.get("/api/session")
    async def session(request:Request):
        return {"required":bool(token),"authenticated":valid(request)}
    @app.post("/api/session")
    async def login(payload:Login,request:Request):
        if request.headers.get("sec-fetch-site")=="cross-site":
            return JSONResponse({"detail":"Cross-site login refused."},status_code=403)
        if token and not hmac.compare_digest(payload.token.encode(),token.encode()):
            return JSONResponse({"detail":"Invalid access token."},status_code=401)
        response=JSONResponse({"required":bool(token),"authenticated":True})
        if token:
            payload_text=f"{int(time.time())+TTL}.{secrets.token_urlsafe(24)}"
            response.set_cookie(COOKIE,payload_text+"."+sign(payload_text),max_age=TTL,
                                httponly=True,samesite="strict",secure=secure,path="/")
        return response
    @app.delete("/api/session")
    async def logout(request:Request):
        if request.headers.get("sec-fetch-site")=="cross-site":
            return JSONResponse({"detail":"Cross-site logout refused."},status_code=403)
        response=JSONResponse({"authenticated":False})
        response.delete_cookie(COOKIE,path="/")
        return response
