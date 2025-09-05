# 使用轻量级 Python 镜像
# FROM python:3.12-slim
FROM harbor.newerabc.com:8443/library/python:3.12-slim

# 设置工作目录
WORKDIR /app

# 替换为国内镜像源 (更新路径到Debian 12的sources文件)
RUN sed -i 's/deb.debian.org/mirrors.tuna.tsinghua.edu.cn/g' /etc/apt/sources.list.d/debian.sources && \
    sed -i 's/security.debian.org/mirrors.tuna.tsinghua.edu.cn/g' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get install -y \
    gcc \
    python3-dev \
    && rm -rf /var/lib/apt/lists/*

# 配置pip缓存和镜像源
RUN pip config set global.cache-dir /app/.pip-cache && \
    pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple && \
    pip config set global.trusted-host pypi.tuna.tsinghua.edu.cn

# 复制依赖文件并安装
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 复制应用代码
COPY app.py ./

# 暴露 Prometheus 采集端口
EXPOSE 8000

# 启动程序
CMD ["python", "app.py"]