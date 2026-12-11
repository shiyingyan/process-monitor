```c

// https://docs.nvidia.com/deploy/nvml-api/group__nvmlDeviceQueries.html#group__nvmlDeviceQueries_1gb0ea5236f5e69e63bf53684a11c233bd
nvmlReturn_t nvmlDeviceGetProcessUtilization ( nvmlDevice_t device, nvmlProcessUtilizationSample_t* utilization, unsigned int* processSamplesCount, unsigned long long lastSeenTimeStamp )

```

```python
import pynvml
import time

try:
    pynvml.nvmlInit()
    device = pynvml.nvmlDeviceGetHandleByIndex(0)  # 使用 GPU 0
    
    # 检查当前 GPU 进程
    processes = pynvml.nvmlDeviceGetProcesses(device)
    print("Running processes:", processes)
    
    # 获取当前 GPU 进程利用率
    timestamp = int(time.time())
    utilization = pynvml.nvmlDeviceGetProcessUtilization(device, timestamp)
    print("GPU Process Utilization:", utilization)
    
    pynvml.nvmlShutdown()
except pynvml.NVMLError as e:
    print("NVML Error:", e)
```
