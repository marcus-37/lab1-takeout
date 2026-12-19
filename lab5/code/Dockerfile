# 实验五 外卖点餐与配送（food）HTTP API 镜像
# 只用 Python 标准库，无第三方依赖，因此无需联网 pip 安装
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

# 只复制业务代码（app/main.py 为入口，监听 0.0.0.0:8080）
COPY app/ ./app/

# 创建普通用户与可写的数据目录（SQLite 数据文件放在 /data）
RUN useradd --create-home appuser \
    && mkdir -p /data \
    && chown appuser:appuser /data

USER appuser
VOLUME ["/data"]
EXPOSE 8080

# 默认启动命令：python -m app.main
CMD ["python", "-m", "app.main"]
