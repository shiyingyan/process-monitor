# 使用轻量级 Python 镜像
FROM python:3.12-slim

# 设置工作目录
WORKDIR /app

# 复制依赖文件并安装
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 复制应用代码
COPY app.py ./

# 暴露 Prometheus 采集端口
EXPOSE 8000

# 启动程序
CMD ["python", "app.py"]