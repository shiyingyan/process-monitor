import asyncio
import dataclasses
import os
import signal
import time
# from concurrent.futures import ThreadPoolExecutor

import psutil
from aiohttp import web
from prometheus_client import generate_latest
from prometheus_client.core import GaugeMetricFamily, CounterMetricFamily, REGISTRY
from prometheus_client.registry import Collector
import context
from log import logger


# 创建线程池
# executor = ThreadPoolExecutor(max_workers=10)


# 您要寻找的特定环境变量，例如：MY_APP_TYPE=backend
class EnvName:
    monitor_enable = 'MONITOR_ENABLE'
    if context.on_k8s:
        app_ns = 'APP_NS'
        app_pod_name = 'APP_POD_NAME'
    else:
        app_ns = 'KUBERNETES_PORT'
        app_pod_name = 'KUBERNETES_SERVICE_PORT'


@dataclasses.dataclass
class Process:
    pid: int
    ns: str
    name: str


class ProcessMetricsCollector(Collector):
    def __init__(self, loop=None):
        self.process_cache = {}
        self.loop = loop

    def register_loop(self, loop):
        self.loop = loop

    def filter_pid(self, pid) -> tuple[str, str] or None:
        try:
            env_file_path = f"/proc/{pid}/environ"
            if not os.path.exists(env_file_path):
                return None

            with open(env_file_path, 'r', encoding='utf-8', errors='ignore') as f:
                environ_str = f.read()
                if not environ_str or not str(environ_str).strip():
                    return None
                sep = '\x00'
                env_list = environ_str.split(sep)
                env_list = [item for item in env_list if item and '=' in item]
                if not env_list:
                    return None

                if context.debug:
                    logger.debug(f'pid={pid}, env_list={env_list}')

                if context.on_k8s:
                    monitor_enable1 = f'{EnvName.monitor_enable}=true'
                    monitor_enable2 = f'{EnvName.monitor_enable}=1'
                    if monitor_enable1 not in env_list and monitor_enable2 not in env_list:
                        return None

                envs = {}
                for item in env_list:
                    nv_t = item.split('=')
                    if len(nv_t) == 2:
                        n, v = nv_t
                    else:
                        n = nv_t[0]
                        v = '='.join(nv_t[1:])
                    envs[n] = v

                ns = envs.get(EnvName.app_ns)
                name = envs.get(EnvName.app_pod_name)
                if ns and name:
                    return (ns, name)
        except (IOError, PermissionError):
            return None

    async def find_target_pids(self) -> dict[int, Process]:
        """同步方法：扫描所有进程，通过环境变量查找目标进程的 PID"""

        pids = {}
        for pid in psutil.pids():
            ns_name_tuple = await asyncio.to_thread(self.filter_pid, pid)
            if not ns_name_tuple:
                continue
            ns, name = ns_name_tuple
            pids[pid] = Process(pid, ns, name)

        if pids:
            await asyncio.to_thread(logger.debug, f'find_target_pids: {pids}')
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
            gpu_mem_used = await self.gpu_mem(p.pid)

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

    def collect(self):
        """同步收集所有目标进程的指标"""
        f = asyncio.run_coroutine_threadsafe(self.a_collect(), self.loop)
        try:
            r = f.result(timeout=5)
            return r
        except TimeoutError:
            logger.exception('TimeoutError')
            try:
                f.cancel()
            except Exception:
                pass
            return []
        except Exception as e:
            logger.exception("Exception")
            return []

    async def a_collect(self):
        """异步收集所有目标进程的指标"""
        st = time.time_ns()
        pids = await self.find_target_pids()
        logger.debug(f'find_target_pids cost:{(time.time_ns() - st) / 1000000} ms')
        if not pids:
            await asyncio.to_thread(logger.info, '没有符合条件的进程')
            return []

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
                gpu_mem_gauge.add_metric([pid_str, ns, name], stats['gpu_mem_used'])

        # 生成并返回 Prometheus 指标列表
        return [cpu_percent, mem_rss_bytes, mem_percent, disk_read_count, disk_write_count, gpu_mem_gauge]

    async def gpu_mem(self, pid) -> int:
        try:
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
                return -1

            # 在 Python 中处理输出（替代 grep + cut）
            output = stdout.decode()
            for line in output.splitlines():
                parts = line.split(", ")
                if len(parts) == 2 and parts[0] == str(pid):
                    return parts[1]  # 返回显存占用
            return -1  # 如果没有匹配的 PID，返回 0
        except FileNotFoundError as fe:
            if fe.filename == 'nvidia-smi':
                logger.warning(f'nvidia-smi not found when getting gpu mem used for pid:{pid}')
                return -1
        except Exception as e:
            logger.exception("Exception")
            return -1  # 如果没有匹配的 PID，返回 0


# __registry = CollectorRegistry(auto_describe=False)
__registry = REGISTRY
__registry._auto_describe = False
__collector = ProcessMetricsCollector()


async def metrics_handler(request):
    """aiohttp 请求处理程序"""
    st = time.time()
    try:
        __registry.register(__collector)
        # await asyncio.to_thread(logger.debug, *[__registry._collector_to_names])

        # output = generate_latest(registry)
        output = await asyncio.to_thread(generate_latest, *[__registry])

        return web.Response(text=output.decode(), content_type='text/plain', charset='utf-8')
    except Exception as e:
        return web.Response(text=f"Internal Server Error: {e}", status=500)
    finally:
        __registry.unregister(__collector)
        await asyncio.to_thread(logger.info, f'metrics_handler cost:{time.time() - st}s')


async def root_handler(request):
    output = ('<html>'
              '<head>'
              '<meta charset="utf-8" />'
              '<meta name="viewport" content="width=device-width, initial-scale=1.0" />'
              '<title>Process Monitor</title>'
              '</head>'
              '<body>'
              '<h1>Process Monitor</h1>'
              'please visit <a href="/metrics">/metrics</a>'
              '</body>'
              '</html>')
    return web.Response(text=output, content_type='text/html', charset='utf-8')


async def main():
    __collector.register_loop(asyncio.get_running_loop())

    app = web.Application()
    app.router.add_get('/', root_handler)
    app.router.add_get('/metrics', metrics_handler)
    runner = web.AppRunner(app)
    site = None

    # 定义信号处理函数
    def handle_exit(sig, frame):
        logger.info(f"\nReceived signal {sig}, shutting down...")

        # 异步清理资源
        async def shutdown():
            if site:
                await site.stop()
            await runner.cleanup()
            # 停止所有异步任务
            tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            [t.cancel() for t in tasks]
            await asyncio.gather(*tasks, return_exceptions=True)
            asyncio.get_running_loop().stop()

        # 创建新任务执行关闭流程
        asyncio.create_task(shutdown())

    # 注册信号处理器
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, handle_exit, sig, None)

    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', 8000)
    await site.start()
    await asyncio.to_thread(logger.info, "Async http server started on port 8000")

    # 使用可取消的 future
    future = asyncio.Future()
    try:
        await future
    except asyncio.CancelledError:
        await asyncio.to_thread(logger.info, "Server shutdown complete")


if __name__ == '__main__':
    asyncio.run(main())
