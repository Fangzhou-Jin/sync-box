# 随手传（sync-box）

在用户自己的设备之间同步文字、图片和小文件的网页，苹果风格界面。和用户用中文交流。

- `app.py`：后端，aiohttp + sqlite；`index.html`：整个前端，单文件；`start.sh`：在服务器上重建容器 `sync-box`
- `test_app.py`：接口测试，`.venv/bin/python -m unittest`，使用临时目录
- 服务器地址和部署命令在 `CLAUDE.local.md`，服务器配置在 `.env`；两者都不进 git

## 约定
- 故意只监听 Tailscale 地址，因为网页没有密码。没有用户同意，不要开放到局域网或公网。
- 数据目录（默认 `~/sync/`）里是用户的真实内容：测试只删自己创建的条目，不要清空。
- 上传的文件除图片外一律强制下载，写操作要检查 `X-Client` 和 Origin，不要去掉。
- 不要把真实的 IP、主机名、用户名或邮箱写进会提交的文件。
