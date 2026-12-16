"""Expose GPU and container metrics of a remote pod, read over one SSH session.

The same session tunnels vLLM, so its port does not have to be public.

Nothing is installed on the pod: a small shell loop prints nvidia-smi and cgroup
values every few seconds, and this process turns the latest sample into metrics.
"""
import csv
import os
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

INTERVAL = 5
STALE_AFTER = 30

GPU_FIELDS = [  # nvidia-smi field, metric name, multiplier
    ("utilization.gpu", "pod_gpu_utilization_ratio", 0.01),
    ("memory.used", "pod_gpu_memory_used_bytes", 1024**2),
    ("memory.total", "pod_gpu_memory_total_bytes", 1024**2),
    ("temperature.gpu", "pod_gpu_temperature_celsius", 1),
    ("power.draw", "pod_gpu_power_watts", 1),
    ("power.limit", "pod_gpu_power_limit_watts", 1),
]

REMOTE = r"""
C=/sys/fs/cgroup
while :; do
  echo BEGIN
  nvidia-smi --query-gpu=index,name,@FIELDS@ --format=csv,noheader,nounits | sed 's/^/gpu,/'
  if [ -f $C/memory.current ]; then
    echo "mem_used,$(cat $C/memory.current)"
    echo "mem_cache,$(awk '$1=="inactive_file"{print $2}' $C/memory.stat)"
    echo "mem_limit,$(cat $C/memory.max)"
    echo "cpu_usec,$(awk '$1=="usage_usec"{print $2}' $C/cpu.stat)"
  elif [ -f $C/memory/memory.usage_in_bytes ]; then
    echo "mem_used,$(cat $C/memory/memory.usage_in_bytes)"
    echo "mem_cache,$(awk '$1=="total_inactive_file"{print $2}' $C/memory/memory.stat)"
    echo "mem_limit,$(cat $C/memory/memory.limit_in_bytes)"
    echo "cpu_nsec,$(cat $C/cpuacct/cpuacct.usage)"
  fi
  for d in / /workspace; do
    [ -d $d ] && df -Pk $d | awk -v d=$d 'NR==2{print "disk," d "," $3 "," $2}'
  done
  echo END
  sleep @INTERVAL@
done
""".replace("@FIELDS@", ",".join(f[0] for f in GPU_FIELDS)).replace("@INTERVAL@", str(INTERVAL))

latest = {"time": 0.0, "lines": []}


def number(text):
    try:
        return float(text)
    except ValueError:  # "[N/A]", "max" or empty
        return None


def label(text):
    return text.replace("\\", "\\\\").replace('"', '\\"')


def to_metrics(rows):
    """Turn one sample (CSV lines) into Prometheus text lines."""
    out, values = [], {}
    for row in csv.reader(rows, skipinitialspace=True):
        if row[0] == "gpu" and len(row) == len(GPU_FIELDS) + 3:
            labels = f'{{gpu="{label(row[1])}",name="{label(row[2])}"}}'
            for (_, metric, factor), raw in zip(GPU_FIELDS, row[3:]):
                value = number(raw)
                if value is not None:
                    out.append(f"{metric}{labels} {value * factor}")
        elif row[0] == "disk" and len(row) == 4:
            for metric, raw in (("used", row[2]), ("total", row[3])):
                value = number(raw)
                if value is not None:
                    out.append(f'pod_disk_{metric}_bytes{{path="{label(row[1])}"}} {value * 1024}')
        elif len(row) == 2:
            values[row[0]] = number(row[1])

    if values.get("mem_used") is not None:
        # Page cache is reclaimable, and loading weights fills it, so leave it out.
        out.append(f"pod_memory_used_bytes {values['mem_used'] - (values.get('mem_cache') or 0)}")
    limit = values.get("mem_limit")
    if limit is not None and limit < 2**60:  # cgroup v1 reports "no limit" as a huge number
        out.append(f"pod_memory_limit_bytes {limit}")
    for key, divisor in (("cpu_usec", 1e6), ("cpu_nsec", 1e9)):
        if values.get(key) is not None:
            out.append("# TYPE pod_cpu_seconds_total counter")
            out.append(f"pod_cpu_seconds_total {values[key] / divisor}")
    return out


def collect():
    host = os.environ.get("SSH_HOST")
    if not host:
        print("SSH_HOST is empty in .env: GPU metrics and the vLLM tunnel are disabled")
        return
    if not os.path.isfile("/run/ssh_key"):
        print("SSH_KEY_PATH in .env does not point to a private key file: GPU metrics and the vLLM tunnel are disabled")
        return
    # ssh refuses keys with open permissions, which is how Windows mounts appear.
    shutil.copyfile("/run/ssh_key", "/tmp/key")
    os.chmod("/tmp/key", 0o600)
    command = [
        "ssh", "-T", "-i", "/tmp/key", "-p", os.environ["SSH_PORT"],
        "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
        # Lets the other containers reach vLLM at http://pod-exporter:8000 without exposing it.
        "-L", f"0.0.0.0:8000:127.0.0.1:{os.environ['VLLM_PORT']}",
        f"{os.environ['SSH_USER']}@{host}", REMOTE,
    ]
    while True:
        print(f"connecting to {host}")
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
        rows = []
        for line in process.stdout:
            line = line.strip()
            if line == "BEGIN":
                rows = []
            elif line == "END":
                if not latest["time"]:
                    print("receiving metrics")
                latest.update(time=time.time(), lines=to_metrics(rows))
            elif line:
                rows.append(line)
        print(f"ssh ended with code {process.wait()}, retrying in 15s")
        time.sleep(15)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        fresh = time.time() - latest["time"] < STALE_AFTER
        lines = [f"pod_ssh_up {int(fresh)}"] + (latest["lines"] if fresh else [])
        body = ("\n".join(lines) + "\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=collect, daemon=True).start()
    ThreadingHTTPServer(("", 9400), Handler).serve_forever()
