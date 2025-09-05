import dataclasses
import os
import asyncio

import aiofiles
from aiohttp import web
import psutil
from prometheus_client import generate_latest
from prometheus_client.core import GaugeMetricFamily, CounterMetricFamily


# 您要寻找的特定环境变量，例如：MY_APP_TYPE=backend
class EnvName:
    monitor_enable = 'MONITOR_ENABLE'
    app_ns = 'APP_NS'
    app_pod_name = 'APP_POD_NAME'


@dataclasses.dataclass
class Process:
    pid: int
    ns: str
    name: str


class ProcessMetricsCollector:
    def __init__(self):
        self.process_cache = {}

    async def find_target_pids(self) -> dict[int, Process]:
        """同步方法：扫描所有进程，通过环境变量查找目标进程的 PID"""
        pids = {}
        for pid in psutil.pids():
            try:
                env_file_path = f"/proc/{pid}/environ"
                if os.path.exists(env_file_path):
                    async with aiofiles.open(env_file_path, 'r', encoding='utf-8', errors='ignore') as f:
                        environ_str = await f.read()
                        sep = '\x00'
                        print(environ_str.split(sep))
                        monitor_enable1 = f'{EnvName.monitor_enable}=true'
                        monitor_enable2 = f'{EnvName.monitor_enable}=1'
                        if monitor_enable1 in environ_str or monitor_enable2 in environ_str:
                            envs = {}
                            for item in environ_str.split(sep):
                                if item and '=' in item:
                                    n, v = item.split('=')
                                    envs[n] = v

                            ns = envs.get(EnvName.app_ns)
                            name = envs.get(EnvName.app_pod_name)
                            if ns and name:
                                pids[pid] = Process(pid, ns, name)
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
            gpu_mem_used = await asyncio.to_thread(self.gpu_mem, p.pid)

            return {
                'cpu_percent': cpu_percent,
                'mem_rss_bytes': mem_info.rss,
                'mem_percent': mem_percent,
                'disk_read_count': io_counters.read_count,
                'disk_write_count': io_counters.write_count,
                'gpu_mem_used': gpu_mem_used
            }
        except (psutil.NoSuchProcess, Exception):
            return None

    async def collect(self):
        """异步收集所有目标进程的指标"""
        pids = await self.find_target_pids()

        # 使用 asyncio.gather 并发获取所有进程的统计数据
        tasks = [self.get_process_stats(psutil.Process(pid)) for pid in pids]
        all_stats = await asyncio.gather(*tasks)

        # 定义 Prometheus 指标对象
        cpu_percent = GaugeMetricFamily("process_cpu_percent", "CPU usage percent of the process.",
                                        labels=['pid', 'ns', 'name'])
        mem_rss_bytes = GaugeMetricFamily("process_memory_bytes", "Resident Set Size memory of the process in bytes.",
                                          labels=['pid', 'ns', 'name'])
        mem_percent = GaugeMetricFamily("process_memory_percent", "Memory usage percent of the process.",
                                        labels=['pid', 'ns', 'name'])
        disk_read_count = CounterMetricFamily("process_disk_read_count_total", "Total number of disk read operations.",
                                              labels=['pid', 'ns', 'name'])
        disk_write_count = CounterMetricFamily("process_disk_write_count_total",
                                               "Total number of disk write operations.", labels=['pid', 'ns', 'name'])
        gpu_mem_gauge = GaugeMetricFamily("process_gpu_mem_bytes",
                                          "gpu mem used of the process in bytes.", labels=['pid', 'ns', 'name'])

        # 遍历结果并填充指标
        for pid, stats in zip(pids.keys(), all_stats):
            if stats:
                pid_str = str(pid)
                ns = pids.get(pid).ns
                name = pids.get(pid).name

                cpu_percent.add_metric([pid_str, ns, name], stats['cpu_percent'])
                mem_rss_bytes.add_metric([pid_str, ns, name], stats['mem_rss_bytes'])
                mem_percent.add_metric([pid_str, ns, name], stats['mem_percent'])
                disk_read_count.add_metric([pid_str, ns, name], stats['disk_read_count'])
                disk_write_count.add_metric([pid_str, ns, name], stats['disk_write_count'])
                gpu_mem_gauge.add_metric([pid_str, ns, name], int(stats['gpu_mem_used']))

        # 生成并返回 Prometheus 指标列表
        return [cpu_percent, mem_rss_bytes, mem_percent, disk_read_count, disk_write_count]

    async def gpu_mem(self, pid) -> str:
        # cmd = f'''nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits 2>/dev/null | grep -w {pid} | cut -d, -f2'''
        """
        使用 asyncio 执行 nvidia-smi 命令，避免 Shell 注入风险
        """
        # 构造命令（不使用 Shell 管道，改用 Python 处理）
        proc = await asyncio.create_subprocess_exec(
            "nvidia-smi",
            "--query-compute-apps=pid,used_memory",
            "--format=csv,noheader,nounits",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            return "-1"

        # 在 Python 中处理输出（替代 grep + cut）
        output = stdout.decode()
        for line in output.splitlines():
            parts = line.split(", ")
            if len(parts) == 2 and parts[0] == str(pid):
                return parts[1]  # 返回显存占用

        return "-1"  # 如果没有匹配的 PID，返回 0


collector = ProcessMetricsCollector()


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
