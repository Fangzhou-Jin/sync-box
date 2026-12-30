#!/usr/bin/env python3
"""随手传：在自己的设备之间同步文字、图片和小文件。"""
import asyncio, io, json, mimetypes, os, re, shutil, sqlite3, time, uuid
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from aiohttp import web
from PIL import Image, ImageDraw, ImageOps

DATA = Path(os.environ.get("DATA", "/data"))
FILES, THUMBS, TMP = DATA / "files", DATA / "thumbs", DATA / "tmp"
BIND = os.environ.get("BIND", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8190"))
HOSTS = {h.strip().lower() for h in os.environ.get("HOSTS", "127.0.0.1,localhost").split(",")}
MAX_FILE = 500 * 1024**2
MAX_TEXT = 200_000
MIN_FREE = float(os.environ.get("MIN_FREE_GB", "20")) * 1024**3   # 硬盘剩余低于这个数就拒绝上传
HERE = Path(__file__).parent
# 只有这些类型允许在浏览器里直接显示，其余一律下载（防止上传的网页文件在本站执行脚本）
INLINE = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/heic", "image/heif", "image/avif"}
mimetypes.add_type("image/heic", ".heic")
mimetypes.add_type("image/heif", ".heif")
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/avif", ".avif")
Image.MAX_IMAGE_PIXELS = 120_000_000

for d in (FILES, THUMBS, TMP):
    d.mkdir(parents=True, exist_ok=True)
for f in TMP.iterdir():      # 上次中断的上传残留
    f.unlink()

db = sqlite3.connect(DATA / "items.db", isolation_level=None)
db.row_factory = sqlite3.Row
db.execute("""CREATE TABLE IF NOT EXISTS items(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, kind TEXT, text TEXT,
  name TEXT, size INTEGER, mime TEXT, device TEXT, client TEXT, ts REAL)""")
listeners: set[asyncio.Queue] = set()
thumb_lock = asyncio.Semaphore(2)


def notify():
    for q in listeners:
        if q.empty():
            q.put_nowait(1)


def device(req):
    ua = req.headers.get("User-Agent", "")
    for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                      ("Macintosh", "Mac"), ("Windows", "Windows"), ("Linux", "Linux")):
        if key in ua:
            return name
    return "其他设备"


def client(req):
    return re.sub(r"[^\w-]", "", req.headers.get("X-Client", ""))[:64]


def safe_name(name):
    name = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "_", name).strip().lstrip(".") or "文件"
    stem, ext = os.path.splitext(name)
    ext = ext[:20]
    while len((stem + ext).encode()) > 200:
        stem = stem[:-1]
    return stem + ext


def claim(tmp, name):
    """把临时文件放进 files/，重名时加 (2)、(3)，绝不覆盖。"""
    stem, ext = os.path.splitext(name)
    n = 1
    while True:
        final = name if n == 1 else f"{stem} ({n}){ext}"
        try:
            os.link(tmp, FILES / final)
            return final
        except FileExistsError:
            n += 1


def add(req, **kw):
    row = dict(id=uuid.uuid4().hex, kind="text", text=None, name=None, size=None, mime=None,
               device=device(req), client=client(req), ts=time.time()) | kw
    db.execute("INSERT INTO items(id,kind,text,name,size,mime,device,client,ts) "
               "VALUES(:id,:kind,:text,:name,:size,:mime,:device,:client,:ts)", row)
    notify()
    return web.json_response({"id": row["id"]})


def get(req):
    row = db.execute("SELECT * FROM items WHERE id=?", (req.match_info["id"],)).fetchone()
    if not row:
        raise web.HTTPNotFound(text="已经被删除")
    return row


@web.middleware
async def guard(req, handler):
    host = (urlsplit("//" + req.host).hostname or "").lower()
    if host not in HOSTS:
        raise web.HTTPForbidden(text="不允许的地址")
    if req.method not in ("GET", "HEAD"):   # 别的网站不能借浏览器往这里写
        origin = req.headers.get("Origin")
        if req.headers.get("X-Client") is None or (origin and urlsplit(origin).netloc.lower() != req.host.lower()):
            raise web.HTTPForbidden(text="来源不对")
    return await handler(req)


async def headers(req, resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    resp.headers.setdefault("Content-Security-Policy",
        "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


async def index(req):
    return web.FileResponse(HERE / "index.html", headers={"Cache-Control": "no-cache"})


async def items(req):
    cond, args = [], []
    kind = req.query.get("kind")
    if kind in ("text", "image", "file"):
        cond.append("kind=?"); args.append(kind)
    where = " WHERE " + " AND ".join(cond) if cond else ""
    try:
        limit = max(1, min(int(req.query.get("limit", 60)), 5000))
    except ValueError:
        raise web.HTTPBadRequest(text="limit 不对")
    rows = db.execute(f"SELECT * FROM items{where} ORDER BY seq DESC LIMIT ?", (*args, limit + 1)).fetchall()
    return web.json_response({"more": len(rows) > limit, "items": [dict(r) for r in rows[:limit]][::-1]},
                             headers={"Cache-Control": "no-store"})


async def post_text(req):
    try:
        body = await req.json()
    except ValueError:
        raise web.HTTPBadRequest(text="请求不是有效的 JSON")
    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise web.HTTPBadRequest(text="内容是空的")
    if len(text) > MAX_TEXT:
        raise web.HTTPRequestEntityTooLarge(MAX_TEXT, len(text), text="文字太长，请存成文件再传")
    return add(req, text=text)


async def post_file(req):
    name = safe_name(unquote(req.headers.get("X-Name", "")))
    size = req.content_length or 0
    if size > MAX_FILE:
        raise web.HTTPRequestEntityTooLarge(MAX_FILE, size, text="单个文件最大 500 MB")
    if shutil.disk_usage(DATA).free - size < MIN_FREE:
        raise web.HTTPInsufficientStorage(text="服务器硬盘空间不足")
    tmp, got = TMP / uuid.uuid4().hex, 0
    try:
        with tmp.open("wb") as f:
            async for chunk in req.content.iter_chunked(1 << 20):
                got += len(chunk)
                if got > MAX_FILE:
                    raise web.HTTPRequestEntityTooLarge(MAX_FILE, got, text="单个文件最大 500 MB")
                await asyncio.to_thread(f.write, chunk)
        if req.content_length is not None and got != req.content_length:
            raise web.HTTPBadRequest(text="上传不完整")
        name = claim(tmp, name)
    finally:
        tmp.unlink(missing_ok=True)
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return add(req, kind="image" if mime in INLINE else "file", name=name, size=got, mime=mime)


async def get_file(req):
    row = get(req)
    path = FILES / (row["name"] or "")
    if not row["name"] or not path.is_file():
        raise web.HTTPNotFound(text="文件已不在服务器上")
    inline = row["mime"] in INLINE and "dl" not in req.query
    return web.FileResponse(path, headers={
        "Content-Type": row["mime"] if inline else "application/octet-stream",
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(row['name'], safe='')}",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "private, no-cache"})


def make_thumb(src, dst):
    with Image.open(src) as im:
        im.draft("RGB", (1600, 1600))
        im = ImageOps.exif_transpose(im)
        im.thumbnail((900, 900))
        im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P", "PA") else "RGB")
        tmp = TMP / uuid.uuid4().hex
        im.save(tmp, "WEBP", quality=82)
    os.replace(tmp, dst)


async def get_thumb(req):
    row = get(req)
    if row["kind"] != "image":
        raise web.HTTPNotFound()
    dst = THUMBS / f"{row['id']}.webp"
    if row["mime"] == "image/gif":
        return await get_file(req)
    if not dst.exists():
        try:
            async with thumb_lock:
                await asyncio.to_thread(make_thumb, FILES / row["name"], dst)
            if not db.execute("SELECT 1 FROM items WHERE id=?", (row["id"],)).fetchone():
                dst.unlink(missing_ok=True)      # 生成期间被删除
                raise web.HTTPNotFound()
        except web.HTTPException:
            raise
        except Exception:                        # 例如 HEIC：交给浏览器自己显示原图
            return await get_file(req)
    return web.FileResponse(dst, headers={"Content-Type": "image/webp", "Cache-Control": "private, no-cache"})


async def delete(req):
    row = get(req)
    if row["name"]:
        (FILES / row["name"]).unlink(missing_ok=True)
        (THUMBS / f"{row['id']}.webp").unlink(missing_ok=True)
    db.execute("DELETE FROM items WHERE id=?", (row["id"],))
    notify()
    return web.json_response({"ok": True})


async def events(req):
    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
    await headers(req, resp)
    await resp.prepare(req)
    q = asyncio.Queue()
    listeners.add(q)
    try:
        await resp.write(b"retry: 2000\ndata: hi\n\n")
        while True:
            try:
                await asyncio.wait_for(q.get(), 20)
                await resp.write(b"data: change\n\n")
            except asyncio.TimeoutError:
                await resp.write(b": ping\n\n")
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        listeners.discard(q)
    return resp


def make_icon():
    im = Image.new("RGB", (720, 720))
    d = ImageDraw.Draw(im)
    for y in range(720):
        t = y / 719
        d.line((0, y, 720, y), fill=(int(70 - 70 * t), int(175 - 63 * t), 255))
    w = "white"
    d.line((360, 460, 360, 190), fill=w, width=52)
    d.line((250, 290, 360, 180, 470, 290), fill=w, width=52, joint="curve")
    d.line((190, 420, 190, 540, 530, 540, 530, 420), fill=w, width=52, joint="curve")
    for x, y in ((250, 290), (470, 290), (190, 420), (530, 420), (360, 460)):
        d.ellipse((x - 26, y - 26, x + 26, y + 26), fill=w)
    b = io.BytesIO()
    im.resize((180, 180), Image.LANCZOS).save(b, "PNG")
    return b.getvalue()


ICON = make_icon()


async def icon(req):
    return web.Response(body=ICON, content_type="image/png", headers={"Cache-Control": "max-age=86400"})


app = web.Application(middlewares=[guard], client_max_size=2 * 1024**2)
app.on_response_prepare.append(headers)
app.add_routes([
    web.get("/", index), web.get("/icon.png", icon), web.get("/apple-touch-icon.png", icon),
    web.get("/api/items", items), web.get("/api/events", events),
    web.post("/api/text", post_text), web.post("/api/file", post_file),
    web.get("/api/file/{id}", get_file), web.get("/api/thumb/{id}", get_thumb),
    web.delete("/api/items/{id}", delete),
])

if __name__ == "__main__":
    # 开机时 Tailscale 可能还没就绪，绑定失败会退出，由 docker 自动重试
    web.run_app(app, host=[BIND, "127.0.0.1"] if BIND != "127.0.0.1" else BIND, port=PORT,
                access_log=None, shutdown_timeout=2)
