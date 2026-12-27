"""Redis session index and non-secret metadata. Refresh-key TTL remains authoritative."""
from datetime import datetime, timezone
import json
import secrets
import time
from uuid import UUID

from app.core.jwt import REFRESH_TOKEN_EXPIRE_DAYS

TTL = REFRESH_TOKEN_EXPIRE_DAYS * 86400


def refresh_key(user_id: int,sid: str) -> str:
    return f"refresh:{user_id}:{sid}"


def version_key(user_id: int) -> str:
    return f"session:version:{user_id}"


def index_key(user_id: int) -> str:
    return f"session:index:{user_id}"


def meta_key(user_id: int,sid: str) -> str:
    return f"session:meta:{user_id}:{sid}"


def scan_key(user_id: int) -> str:
    return f"session:scan:{user_id}"


def now_ms() -> int:
    return int(time.time()*1000)


def device_info(agent: str | None) -> dict:
    # Derive a coarse, non-authoritative label only. Do not retain the raw
    # user-agent, IP address, or any device/browser fingerprint.
    ua = (agent or "")[:512].lower()
    platform = next((name for fragments,name in (
        (("android",),"Android"),(("iphone","ipad","ipod"),"iOS"),(("windows",),"Windows"),
        (("macintosh","mac os"),"macOS"),(("linux",),"Linux"),
    ) if any(fragment in ua for fragment in fragments)),None)
    browser = next((name for fragments,name in (
        (("edg/","edga/","edgios/"),"Edge"),(("opr/","opera"),"Opera"),
        (("firefox/","fxios/"),"Firefox"),(("chrome/","crios/"),"Chrome"),(("safari/",),"Safari"),
    ) if any(fragment in ua for fragment in fragments)),None)
    return {"browser":browser,"platform":platform}


def metadata(agent: str | None,issued: bool) -> str:
    stamp=now_ms()
    return json.dumps({**device_info(agent),"created_at":stamp if issued else None,"last_used_at":stamp})


_ISSUE = """
local generation = redis.call('GET', KEYS[1]) or '1'
if ARGV[6] ~= '' and ARGV[6] ~= generation then return 0 end
redis.call('SET', KEYS[2], generation, 'EX', ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', ARGV[3])
redis.call('ZADD', KEYS[3], tonumber(ARGV[3]) + tonumber(ARGV[1]) * 1000, ARGV[2])
redis.call('EXPIRE', KEYS[3], ARGV[1])
redis.call('SET', KEYS[4], ARGV[4], 'EX', ARGV[1])
if ARGV[5] == '1' then redis.call('SET', KEYS[5], 'done', 'EX', ARGV[1]) end
return 1
"""

_TOUCH = """
local generation = redis.call('GET', KEYS[1]) or '1'
if redis.call('GET', KEYS[2]) ~= generation then return 0 end
local ttl = redis.call('PTTL', KEYS[2])
if ttl <= 0 then return 0 end
local incoming = cjson.decode(ARGV[3])
local ok, old = pcall(cjson.decode, redis.call('GET', KEYS[4]) or '{}')
if ok and type(old) == 'table' then
    if old.created_at ~= nil then incoming.created_at = old.created_at end
    if incoming.browser == cjson.null and old.browser ~= nil then incoming.browser = old.browser end
    if incoming.platform == cjson.null and old.platform ~= nil then incoming.platform = old.platform end
    if type(old.last_used_at) == 'number' and old.last_used_at > incoming.last_used_at then
        incoming.last_used_at = old.last_used_at
    end
end
redis.call('SET', KEYS[4], cjson.encode(incoming), 'PX', ttl)
redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', ARGV[2])
redis.call('ZADD', KEYS[3], tonumber(ARGV[2]) + ttl, ARGV[1])
redis.call('EXPIRE', KEYS[3], ARGV[4])
return 1
"""

_REVOKE_ONE = """
if ARGV[2] == '1' then
    local generation = redis.call('GET', KEYS[1]) or '1'
    if redis.call('GET', KEYS[5]) ~= generation then return 0 end
end
redis.call('DEL', KEYS[2], KEYS[4])
redis.call('ZREM', KEYS[3], ARGV[1])
return 1
"""

_REVOKE_OTHERS = """
local generation = redis.call('GET', KEYS[1]) or '1'
if redis.call('GET', KEYS[2]) ~= generation then return 0 end
local ttl = redis.call('PTTL', KEYS[2])
if ttl <= 0 then return 0 end
redis.call('SET', KEYS[1], ARGV[1])
redis.call('SET', KEYS[2], ARGV[1], 'PX', ttl)
redis.call('DEL', KEYS[3])
redis.call('ZADD', KEYS[3], tonumber(ARGV[3]) + ttl, ARGV[2])
redis.call('EXPIRE', KEYS[3], ARGV[4])
redis.call('SET', KEYS[4], 'done', 'EX', ARGV[4])
return 1
"""

_REVOKE_ALL = """
redis.call('SET', KEYS[1], ARGV[1])
redis.call('DEL', KEYS[2])
redis.call('SET', KEYS[3], 'done', 'EX', ARGV[2])
return 1
"""


_REVOKE_ALL_IF_CURRENT = """
local generation = redis.call('GET', KEYS[1]) or '1'
if generation ~= ARGV[1] then return 0 end
if ARGV[2] == '1' and redis.call('GET', KEYS[4]) ~= generation then return 0 end
redis.call('SET', KEYS[1], ARGV[3])
redis.call('DEL', KEYS[2])
redis.call('SET', KEYS[3], 'done', 'EX', ARGV[4])
return 1
"""


def valid_sid(sid: str) -> bool:
    try:
        return str(UUID(sid)) == sid
    except (ValueError,TypeError,AttributeError):
        return False


def timestamp(value):
    if not isinstance(value,(int,float)) or isinstance(value,bool):
        return None
    try:
        return datetime.fromtimestamp(value/1000,timezone.utc)
    except (ValueError,OverflowError,OSError):
        return None


def render_session(sid: str,expires_ms: float,raw: str | None) -> dict:
    try:
        info=json.loads(raw or '{}')
        if not isinstance(info,dict):
            info={}
    except (TypeError,ValueError):
        info={}
    return {"id":sid,"created_at":timestamp(info.get('created_at')),"last_used_at":timestamp(info.get('last_used_at')),
            "expires_at":timestamp(expires_ms),"browser":info.get('browser'),"platform":info.get('platform')}


class SessionStore:
    def __init__(self,redis):
        self.redis=redis

    async def issue(self,uid: int,sid: str,agent: str | None = None,*,fresh_account: bool = False, expected_generation: str | None = None) -> bool:
        return bool(await self.redis.eval(_ISSUE,5,version_key(uid),refresh_key(uid,sid),index_key(uid),meta_key(uid,sid),scan_key(uid),TTL,sid,now_ms(),metadata(agent,True),int(fresh_account),expected_generation or ''))

    async def touch(self,uid: int,sid: str,agent: str | None = None) -> bool:
        return bool(await self.redis.eval(_TOUCH,4,version_key(uid),refresh_key(uid,sid),index_key(uid),meta_key(uid,sid),sid,now_ms(),metadata(agent,False),TTL))

    async def revoke_one(self,uid: int,sid: str,actor_sid: str | None = None) -> bool:
        return bool(await self.redis.eval(_REVOKE_ONE,5,version_key(uid),refresh_key(uid,sid),index_key(uid),meta_key(uid,sid),refresh_key(uid,actor_sid or sid),sid,int(actor_sid is not None)))

    async def revoke_others(self,uid: int,current: str) -> bool:
        return bool(await self.redis.eval(_REVOKE_OTHERS,4,version_key(uid),refresh_key(uid,current),index_key(uid),scan_key(uid),secrets.token_hex(16),current,now_ms(),TTL))

    async def revoke_all(self,uid: int):
        await self.redis.eval(_REVOKE_ALL,3,version_key(uid),index_key(uid),scan_key(uid),secrets.token_hex(16),TTL)

    async def revoke_all_if_current(self, uid: int, generation: str, sid: str | None = None) -> bool:
        return bool(await self.redis.eval(_REVOKE_ALL_IF_CURRENT, 4,
            version_key(uid), index_key(uid), scan_key(uid), refresh_key(uid, sid or ""),
            generation, int(sid is not None), secrets.token_hex(16), TTL))

    async def discover_legacy(self,uid: int) -> bool:
        # Bounded migration for sessions issued before the index existed.
        # Never use KEYS or scan the entire Redis keyspace in one request.
        marker=await self.redis.get(scan_key(uid))
        if marker == 'done':
            return True
        try:
            cursor=int(marker or 0)
        except ValueError:
            cursor=0
        prefix=f"refresh:{uid}:"
        for _ in range(8):
            cursor,keys=await self.redis.scan(cursor=cursor,match=prefix+'*',count=200)
            sids=[key[len(prefix):] for key in keys if key.startswith(prefix) and valid_sid(key[len(prefix):])]
            if sids:
                pipe=self.redis.pipeline(transaction=False)
                pipe.get(version_key(uid))
                for sid in sids:
                    pipe.get(refresh_key(uid,sid))
                    pipe.pttl(refresh_key(uid,sid))
                values=await pipe.execute()
                generation=values[0] or '1'
                stamp=now_ms()
                mapping={sid:stamp+values[i*2+2] for i,sid in enumerate(sids) if values[i*2+1]==generation and values[i*2+2]>0}
                if mapping:
                    await self.redis.zadd(index_key(uid),mapping)
                    await self.redis.expire(index_key(uid),TTL)
            if cursor == 0:
                await self.redis.set(scan_key(uid),'done',ex=TTL)
                return True
        await self.redis.set(scan_key(uid),str(cursor),ex=3600)
        return False

    async def list(self,uid: int,current: str,agent: str | None,offset: int,limit: int) -> dict | None:
        if not await self.touch(uid,current,agent):
            return None
        complete=await self.discover_legacy(uid)
        stamp=now_ms()
        await self.redis.zremrangebyscore(index_key(uid),'-inf',stamp)
        current_score=await self.redis.zscore(index_key(uid),current)
        # Paging is by index offset; inactive rows are omitted. Rotation
        # replaces the index, and expiration prunes it on each list request.
        window=limit*2+1
        rows=await self.redis.zrevrange(index_key(uid),offset,offset+window-1,withscores=True)
        ids=[sid for sid,_ in rows if sid != current and valid_sid(sid)]
        lookup=[current,*ids]
        keys=[version_key(uid),*[refresh_key(uid,sid) for sid in lookup],*[meta_key(uid,sid) for sid in lookup]]
        values=await self.redis.mget(keys)
        generation=values[0] or '1'
        size=len(lookup)
        if current_score is None or values[1] != generation:
            return None
        current_data=render_session(current,current_score,values[1+size])
        saved=dict(zip(lookup,values[1:1+size]))
        details=dict(zip(lookup,values[1+size:]))
        sessions=[]
        scanned=0
        for sid,score in rows:
            scanned+=1
            if sid != current and saved.get(sid)==generation and score>stamp:
                sessions.append(render_session(sid,score,details.get(sid)))
                if len(sessions)>=limit:
                    break
        next_offset=offset+scanned if scanned<len(rows) or len(rows)==window else None
        return {"current_session":current_data,"sessions":sessions,"next_offset":next_offset,"legacy_scan_pending":not complete}
