"""采集跑分机器的配置写进报告：没有机器配置的性能数字不算数。"""
import os
import platform
import subprocess


def _read(p):
    try:
        with open(p) as f:
            return f.read()
    except OSError:
        return ''


def collect(target_url):
    cpu = ''
    for line in _read('/proc/cpuinfo').splitlines():
        if line.startswith('model name'):
            cpu = line.split(':', 1)[1].strip()
            break
    mem_kb = 0
    for line in _read('/proc/meminfo').splitlines():
        if line.startswith('MemTotal'):
            mem_kb = int(line.split()[1])
    disks = ''
    try:
        disks = subprocess.run(['lsblk', '-d', '-o', 'NAME,ROTA,SIZE,MODEL'], capture_output=True, text=True,
                               timeout=5).stdout.strip()
    except Exception:
        pass
    return {
        '说明': '这是跑分程序所在机器；引擎在别处时，引擎机器配置须另行填写 engine_host',
        'cpu': cpu or platform.processor(), 'cores': os.cpu_count(),
        'memory_gib': round(mem_kb / 1048576, 1), 'disks': disks,
        'kernel': platform.release(), 'python': platform.python_version(),
        'cgroup_memory_max': _read('/sys/fs/cgroup/memory.max').strip() or None,
        'target': target_url,
    }
