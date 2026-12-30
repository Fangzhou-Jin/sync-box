"""接口测试，使用临时目录，不碰真实数据：python -m unittest"""
import io, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

os.environ["DATA"] = tempfile.mkdtemp()
os.environ["HOSTS"] = "127.0.0.1"
os.environ["MIN_FREE_GB"] = "0"      # 测试结果不受本机剩余空间影响
import app as sync
from aiohttp.test_utils import AioHTTPTestCase
from PIL import Image

H = {"X-Client": "test"}


class Api(AioHTTPTestCase):
    async def get_application(self):
        return sync.app

    # aiohttp 的应用只能启动一次，所以全部放在一个测试里分步检查
    async def test_all(self):
        c = self.client

        async def upload(name, data):
            r = await c.post("/api/file", data=data, headers=H | {"X-Name": quote(name)})
            self.assertEqual(r.status, 200)
            return (await r.json())["id"]

        async def items(q=""):
            return (await (await c.get("/api/items" + q)).json())["items"]

        with self.subTest("网页"):
            r = await c.get("/")
            self.assertEqual(r.status, 200)
            self.assertIn("frame-ancestors 'none'", r.headers["Content-Security-Policy"])

        with self.subTest("拒绝陌生地址和跨站写入"):
            self.assertEqual((await c.get("/", headers={"Host": "evil.example"})).status, 403)
            self.assertEqual((await c.post("/api/text", json={"text": "x"})).status, 403)
            r = await c.post("/api/text", json={"text": "x"}, headers=H | {"Origin": "http://evil.example"})
            self.assertEqual(r.status, 403)

        with self.subTest("文字"):
            for bad in (b"not json", b"[]", b'{"text":1}', b'{"text":"  "}'):
                self.assertEqual((await c.post("/api/text", data=bad, headers=H)).status, 400, bad)
            self.assertEqual((await c.post("/api/text", json={"text": "你好"}, headers=H)).status, 200)
            self.assertEqual([i["text"] for i in await items("?kind=text")], ["你好"])

        with self.subTest("文件：重名不覆盖、强制下载、路径安全"):
            a, b = await upload("a.html", b"<p>1"), await upload("a.html", b"<p>2")
            await upload("../../x.txt", b"x")
            self.assertEqual([i["name"] for i in await items("?kind=file")], ["a.html", "a (2).html", "_.._x.txt"])
            for i, body in ((a, b"<p>1"), (b, b"<p>2")):
                r = await c.get(f"/api/file/{i}")
                self.assertEqual(await r.read(), body)
                self.assertTrue(r.headers["Content-Disposition"].startswith("attachment"))
                self.assertEqual(r.headers["Content-Type"], "application/octet-stream")

        with self.subTest("硬盘空间不足时拒绝上传"), patch.object(sync, "MIN_FREE", float("inf")):
            r = await c.post("/api/file", data=b"x", headers=H | {"X-Name": "full.txt"})
            self.assertEqual(r.status, 507)

        with self.subTest("图片缩略图和删除"):
            buf = io.BytesIO()
            Image.new("RGB", (2000, 1000), "red").save(buf, "PNG")
            i = await upload("图.png", buf.getvalue())
            r = await c.get(f"/api/thumb/{i}")
            self.assertEqual(Image.open(io.BytesIO(await r.read())).size, (900, 450))
            self.assertEqual((await c.delete(f"/api/items/{i}", headers=H)).status, 200)
            self.assertEqual((await c.get(f"/api/file/{i}")).status, 404)
            self.assertFalse((Path(os.environ["DATA"]) / "files" / "图.png").exists())


if __name__ == "__main__":
    unittest.main()
