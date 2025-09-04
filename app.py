import os
import asyncio
from aiohttp import web
import psutil
from prometheus_client import generate_latest
from prometheus_client.core import GaugeMetricFamily, CounterMetricFamily

# 您要寻找的特定环境变量，例如：MY_APP_TYPE=backend
ENV_KEY = os.environ.get('TARGET_ENV_KEY', 'TARGET_PROCESS_IDENTIFIER')
ENV_VALUE = os.environ.get('TARGET_ENV_VALUE', 'true')


class ProcessMetricsCollector:
    def __init__(self, env_key, env_value):
        self.env_key = env_key
        self.env_value = env_value
        self.process_cache = {}

    def find_target_pids(self):
        """同步方法：扫描所有进程，通过环境变量查找目标进程的 PID"""
        pids = []
        for pid in psutil.pids():
            try:
                env_file_path = f"/proc/{pid}/environ"
                if os.path.exists(env_file_path):
                    with open(env_file_path, 'r', encoding='utf-8', errors='ignore') as f:
                        environ_str = f.read().replace('\x00', '\n')
                        if f"{self.env_key}={self.env_value}" in environ_str:
                            pids.append(pid)
            except (IOError, PermissionError):
                continue
        return pids

    async def get_process_stats(self, p):
        """异步获取单个进程的资源使用情况"""
        try:
            # psutil 的大部分方法是同步的，但它们通常执行得很快。
            # 为了将其包装成异步任务，我们可以使用 asyncio.to_thread
            # 来避免阻塞主事件循环，尤其是在获取 CPU 使用率时。
            # CPU 使用率通常需要一个非零的等待时间。
            cpu_percent = await asyncio.to_thread(p.cpu_percent, interval=0.1)
            mem_info = await asyncio.to_thread(p.memory_info)
            mem_percent = await asyncio.to_thread(p.memory_percent)
            io_counters = await asyncio.to_thread(p.io_counters)

            return {
                'cpu_percent': cpu_percent,
                'mem_rss_bytes': mem_info.rss,
                'mem_percent': mem_percent,
                'disk_read_count': io_counters.read_count,
                'disk_write_count': io_counters.write_count,
            }
        except (psutil.NoSuchProcess, Exception):
            return None

    async def collect(self):
        """异步收集所有目标进程的指标"""
        pids = self.find_target_pids()

        # 使用 asyncio.gather 并发获取所有进程的统计数据
        tasks = [self.get_process_stats(psutil.Process(pid)) for pid in pids]
        all_stats = await asyncio.gather(*tasks)

        # 定义 Prometheus 指标对象
        cpu_percent = GaugeMetricFamily("process_cpu_percent", "CPU usage percent of the process.", labels=['pid'])
        mem_rss_bytes = GaugeMetricFamily("process_memory_bytes", "Resident Set Size memory of the process in bytes.",
                                          labels=['pid'])
        mem_percent = GaugeMetricFamily("process_memory_percent", "Memory usage percent of the process.",
                                        labels=['pid'])
        disk_read_count = CounterMetricFamily("process_disk_read_count_total", "Total number of disk read operations.",
                                              labels=['pid'])
        disk_write_count = CounterMetricFamily("process_disk_write_count_total",
                                               "Total number of disk write operations.", labels=['pid'])

        # 遍历结果并填充指标
        for pid, stats in zip(pids, all_stats):
            if stats:
                pid_str = str(pid)
                cpu_percent.add_metric([pid_str], stats['cpu_percent'])
                mem_rss_bytes.add_metric([pid_str], stats['mem_rss_bytes'])
                mem_percent.add_metric([pid_str], stats['mem_percent'])
                disk_read_count.add_metric([pid_str], stats['disk_read_count'])
                disk_write_count.add_metric([pid_str], stats['disk_write_count'])

        # 生成并返回 Prometheus 指标列表
        return [cpu_percent, mem_rss_bytes, mem_percent, disk_read_count, disk_write_count]


collector = ProcessMetricsCollector(ENV_KEY, ENV_VALUE)


async def metrics_handler(request):
    """aiohttp 请求处理程序"""
    try:
        registry = collector
        output = generate_latest(registry)
        return web.Response(text=output.decode(), content_type='text/plain; charset=utf-8')
    except Exception as e:
        return web.Response(text=f"Internal Server Error: {e}", status=500)


async def main():
    app = web.Application()
    app.router.add_get('/metrics', metrics_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', 8000)
    await site.start()
    print("Async http server started on port 8000")


if __name__ == '__main__':
    asyncio.run(main())