# 只装依赖；程序由 start.sh 以只读方式挂载到 /app
FROM python:3.14-slim
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
