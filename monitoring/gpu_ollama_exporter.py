"""GPU와 Ollama의 상태를 읽어 Prometheus가 가져갈 수 있는 숫자로 보여 주는 프로그램.

Python에 들어 있는 기능만 쓰므로 따로 설치할 것이 없다.
Prometheus가 http://PC1의IP:9835/metrics 를 부를 때마다 새로 읽는다.
"""
import json
import os
import shutil
import subprocess
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.getenv("PORT", "9835"))
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
MODELS = os.getenv("REQUIRED_MODELS", "gemma3:4b embeddinggemma").split()
DISK = os.getenv("WINDOWS_DISK", "/mnt/c")

# WSL에서는 nvidia-smi가 이 폴더에 있고, systemd로 켠 프로그램은 이 폴더를 모른다.
WSL_SMI = "/usr/lib/wsl/lib/nvidia-smi"
SMI = os.getenv("NVIDIA_SMI") or (WSL_SMI if os.path.exists(WSL_SMI) else shutil.which("nvidia-smi"))

# nvidia-smi에 물어볼 항목: (우리가 붙인 이름, 곱할 값). MiB는 바이트로, %는 0~1로 바꾼다.
MIB = 1024 * 1024
GPU_FIELDS = {
    "utilization.gpu": ("pc_gpu_utilization_ratio", 0.01),
    "memory.used": ("pc_gpu_memory_used_bytes", MIB),
    "memory.total": ("pc_gpu_memory_total_bytes", MIB),
    "temperature.gpu": ("pc_gpu_temperature_celsius", 1),
    "power.draw": ("pc_gpu_power_watts", 1),
}
# 열 때문에 느려졌는지 묻는 항목. 드라이버 버전에 따라 이름이 달라서 둘 다 물어본다.
HEAT_NAMES = ["clocks_event_reasons", "clocks_throttle_reasons"]


def ask_smi(fields):
    """nvidia-smi에 항목을 묻고 {항목: 글자}로 돌려준다. 실패하면 빈 것을 돌려준다."""
    if not SMI:
        return {}
    try:
        out = subprocess.run([SMI, "--query-gpu=" + ",".join(fields), "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return {}
    if out.returncode != 0 or not out.stdout.strip():
        return {}
    values = [v.strip() for v in out.stdout.strip().splitlines()[0].split(",")]
    return dict(zip(fields, values)) if len(values) == len(fields) else {}


def read_gpu():
    raw = ask_smi(list(GPU_FIELDS))
    lines = [f"pc_gpu_up {int(bool(raw))}"]
    for field, (name, scale) in GPU_FIELDS.items():
        try:
            lines.append(f"{name} {round(float(raw[field]) * scale, 4)}")
        except (KeyError, ValueError):
            pass  # [N/A]처럼 숫자가 아니면 지어내지 않고 뺀다
    return lines


def read_heat():
    for name in HEAT_NAMES:
        raw = ask_smi([name + ".sw_thermal_slowdown", name + ".hw_thermal_slowdown"])
        states = [v for v in raw.values() if v in ("Active", "Not Active")]
        if states:
            return [f"pc_gpu_thermal_slowdown {int('Active' in states)}"]
    return []


def ask_ollama(path):
    with urllib.request.urlopen(OLLAMA_URL + path, timeout=3) as r:
        return json.load(r).get("models") or []


def full_name(name):
    return name if ":" in name else name + ":latest"


def read_ollama():
    try:
        loaded, installed = ask_ollama("/api/ps"), ask_ollama("/api/tags")
    except (OSError, ValueError):
        return ["pc_ollama_up 0"]
    lines = ["pc_ollama_up 1", f"pc_ollama_models_loaded {len(loaded)}"]
    for m in loaded:
        label = '{model="%s"}' % m["name"].removesuffix(":latest")
        lines.append(f"pc_ollama_model_size_bytes{label} {m.get('size', 0)}")
        lines.append(f"pc_ollama_model_gpu_bytes{label} {m.get('size_vram', 0)}")
    have = {full_name(m["name"]) for m in installed}
    for name in MODELS:
        lines.append('pc_ollama_model_installed{model="%s"} %d' % (name, full_name(name) in have))
    return lines


def read_disk():
    """Windows C 드라이브의 크기와 남은 공간. WSL의 디스크 파일도 보통 여기에 저장된다."""
    if not os.path.ismount(DISK):
        return []
    try:
        d = shutil.disk_usage(DISK)
    except OSError:
        return []
    return [f"pc_windows_disk_total_bytes {d.total}", f"pc_windows_disk_free_bytes {d.free}"]


def collect():
    """네 가지를 동시에 읽는다. 하나가 느리거나 실패해도 나머지는 나온다."""
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(f) for f in (read_gpu, read_heat, read_ollama, read_disk)]
        lines = [line for job in jobs for line in job.result()]
    names = dict.fromkeys(line.split("{")[0].split(" ")[0] for line in lines)
    out = []
    for name in names:  # Prometheus 형식: 같은 이름끼리 모으고, 앞에 종류를 적는다
        out.append(f"# TYPE {name} gauge")
        out += [line for line in lines if line.split("{")[0].split(" ")[0] == name]
    return "\n".join(out) + "\n"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        body = collect().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass  # 15초마다 부르므로 접속 기록은 남기지 않는다


if __name__ == "__main__":
    print(f"포트 {PORT}, nvidia-smi: {SMI or '찾지 못함'}, Ollama: {OLLAMA_URL}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
