# 随手传（sync-box）

在自己的设备之间同步文字、图片和小文件的网页。装在一台自己的 Linux 机器上，手机和电脑用浏览器打开就能用，不用装 App，也不用登录。

<img src="docs/screenshot.png" width="560" alt="随手传界面">

## 功能

- 文字、链接一键拷贝；图片有缩略图；单个文件最大 500 MB
- 实时同步：一台设备发出，其他打开的设备马上看到
- 支持拖拽、粘贴截图、多选上传，有进度，失败可以重试
- 内容一直保留，直到你删除；文件原样保存在服务器的普通文件夹里
- 苹果风格界面，自动跟随浅色和深色模式
- 后端一个 Python 文件，前端一个 HTML 文件，只依赖 aiohttp 和 Pillow

## 安全

**网页没有密码。** 它只监听 Tailscale 地址和本机，能连到这台机器的 Tailscale 设备都可以查看和删除全部内容。不要把端口开放到局域网或公网。

## 安装

需要一台装有 Docker 和 [Tailscale](https://tailscale.com) 的 Linux 机器，其他设备也要连上同一个 Tailscale 网络。

```bash
git clone https://github.com/Fangzhou-Jin/sync-box.git
cd sync-box
./start.sh
```

脚本会构建镜像、启动容器并显示网址。机器重启后容器会自动恢复。

需要改设置时，把 `.env.example` 复制成 `.env`，填好后重新运行 `./start.sh`：

| 设置 | 默认值 | 说明 |
|---|---|---|
| `TS_IP` | 自动获取 | 监听的 Tailscale 地址 |
| `HOSTS` | Tailscale 地址和主机名 | 允许用哪些地址打开网页，逗号分隔 |
| `PORT` | `8190` | 端口 |
| `DATA_DIR` | `~/sync` | 数据目录 |
| `MIN_FREE_GB` | `20` | 硬盘剩余空间低于多少 GB 时拒绝上传，小硬盘可以调低 |
| `IMAGE` | 自动构建 | 改用已有的、带 aiohttp 和 Pillow 的镜像 |

**备份**：复制数据目录即可。`files/` 是原文件，`items.db` 是文字和记录。

## 命令行

写操作必须带 `X-Client` 请求头，内容任意；文件名要做 URL 编码。

```bash
# 发文字
curl -H 'X-Client: cli' -d '{"text":"你好"}' http://<地址>:8190/api/text
# 发文件
curl -H 'X-Client: cli' -H 'X-Name: photo.jpg' --data-binary @photo.jpg http://<地址>:8190/api/file
# 查看最近 10 条
curl 'http://<地址>:8190/api/items?limit=10'
```

## 开发

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest
DATA=/tmp/sync-box-dev .venv/bin/python app.py
```

最后一条命令会在 http://127.0.0.1:8190 启动，数据放在临时目录。

## 许可证

[MIT](LICENSE)
