import subprocess
import argparse
import sys
import time

from typing_extensions import deprecated


@deprecated

def get_pod_node(namespace, pod_name):
    """获取Pod所在的节点名称"""
    cmd = f"kubectl -n {namespace} get pod {pod_name} -o=jsonpath='{{.spec.nodeName}}'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True, check=True)
    return result.stdout.strip()

def get_container_id(namespace, pod_name):
    """获取Pod中主容器的ID"""
    cmd = f"kubectl -n {namespace} get pod {pod_name} -o=jsonpath='{{.status.containerStatuses[0].containerID}}'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True, check=True)
    return result.stdout.strip().replace("docker://", "")

def get_host_pid_and_gpu_memory(node, container_id):
    """合并获取PID和GPU内存使用的操作，减少SSH连接次数"""
    # 使用更高效的命令组合，直接在远程节点上完成所有操作
    cmd = (
        f"ssh -o BatchMode=yes -o ConnectTimeout=1 -o ControlMaster=auto "
        f"-o ControlPath=/tmp/ssh-%r@%h:%p -o ControlPersist=10s "
        f"-i /root/.ssh/id_rsa {node} "
        f"'PID=$(docker inspect -f \'{{{{.State.Pid}}}}\' {container_id}); "
        f"MEM=$(nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits 2>/dev/null | grep -w $PID | cut -d, -f2); "
        f"echo -n \"$PID,$MEM\"'"
    )
    
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True, check=True)
    
    # 解析结果
    parts = result.stdout.strip().split(',')
    if len(parts) == 2:
        pid, memory = parts
        # 移除可能的前导空格
        memory = memory.strip()
        if pid.isdigit() and memory.isdigit():
            return pid, f"{memory} MiB"
    
    # 回退逻辑
    print(f"解析结果失败，原始输出: {result.stdout.strip()}")
    
    # 单独获取PID
    pid_cmd = (
        f"ssh -o BatchMode=yes -o ControlPath=/tmp/ssh-%r@%h:%p "
        f"-i /root/.ssh/id_rsa {node} "
        f"'docker inspect -f \'{{{{.State.Pid}}}}\' {container_id}'"
    )
    pid = subprocess.run(pid_cmd, shell=True, capture_output=True, text=True, check=True).stdout.strip()
    
    if not pid.isdigit():
        print(f"获取PID失败，容器ID: {container_id}")
        sys.exit(1)
    
    # 单独获取内存
    mem_cmd = (
        f"ssh -o BatchMode=yes -o ControlPath=/tmp/ssh-%r@%h:%p "
        f"-i /root/.ssh/id_rsa {node} "
        f"'nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits 2>/dev/null | grep -w {pid} | cut -d, -f2'"
    )
    memory_output = subprocess.run(mem_cmd, shell=True, capture_output=True, text=True, check=True).stdout.strip()
    
    if memory_output.isdigit():
        memory_usage = f"{memory_output} MiB"
    else:
        memory_usage = "未找到对应进程的GPU显存使用信息"
    
    return pid, memory_usage

def main():
    start_time = time.time()
    parser = argparse.ArgumentParser(description='获取Kubernetes Pod的GPU显存使用情况')
    parser.add_argument('-n', '--namespace', required=True, help='Pod所在的命名空间')
    parser.add_argument('-p', '--pod', required=True, help='Pod名称')
    args = parser.parse_args()
    
    namespace = args.namespace
    pod_name = args.pod
    
    print(f"正在获取Pod {namespace}/{pod_name} 的GPU显存使用情况...")
    
    # 获取节点名称
    node = get_pod_node(namespace, pod_name)
    print(f"Pod运行在节点: {node}")
    
    # 获取容器ID
    container_id = get_container_id(namespace, pod_name)
    print(f"容器ID: {container_id}")
    
    # 合并获取PID和GPU内存
    pid, memory_usage = get_host_pid_and_gpu_memory(node, container_id)
    print(f"容器在宿主机上的PID: {pid}")
    print(f"Pod {namespace}/{pod_name} 的GPU显存使用量: {memory_usage}")
    
    end_time = time.time()
    print(f"[总耗时: {end_time - start_time:.4f}s] 操作完成")

if __name__ == "__main__":
    main()    
