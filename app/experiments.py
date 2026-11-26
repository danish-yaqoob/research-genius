"""Bounded bundled experiments and a digest-approved optional Docker worker."""
import hashlib
import os
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

BUNDLED = Path(__file__).with_name("prime_experiment.py")
OUTPUT_LIMIT = 65_536


def digest(source):
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def builtin(limit):
    source = BUNDLED.read_text(encoding="utf-8")
    meta = {"environment": f"Python {platform.python_version()} standard library", "digest": digest(source)}
    try:
        process = subprocess.run([sys.executable, "-I", str(BUNDLED), str(limit)], capture_output=True,
                                 encoding="utf-8", timeout=8, check=True)
        return source, {**meta, "state": "done", "stdout": process.stdout, "stderr": process.stderr,
                        "observation": json.loads(process.stdout)}
    except (OSError, subprocess.SubprocessError, ValueError):
        return source, {**meta, "state": "failed", "message": "Bundled experiment failed or timed out."}


def worker_available():
    return bool(os.getenv("RG_WORKER_IMAGE") and shutil.which("docker"))


def docker_worker(experiment):
    """Run only a previously approved artifact. Source arrives on stdin; there are no mounts."""
    image = os.getenv("RG_WORKER_IMAGE")
    if not worker_available():
        return {"state": "failed", "message": "Docker execution is disabled on this server."}
    source = experiment["source"]
    if digest(source) != experiment["digest"]:
        return {"state": "failed", "message": "Artifact digest mismatch."}
    name = "researchgenius-" + experiment["id"]
    try:
        image_id = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", image],
                                           stderr=subprocess.DEVNULL, timeout=5, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return {"state": "failed", "message": "Configured worker image is unavailable locally."}
    command = ["docker", "run", "--rm", "--pull=never", "--name", name, "--network=none", "--read-only",
               "--log-driver=none", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user=65534:65534",
               "--memory=256m", "--memory-swap=256m", "--cpus=1", "--pids-limit=32",
               "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=16m", "--env=OPENBLAS_NUM_THREADS=1",
               "--env=MPLBACKEND=Agg", "--env=MPLCONFIGDIR=/tmp", "--entrypoint=python",
               "-i", image_id, "-I", "-"]
    chunks = []
    exceeded = threading.Event()

    def read_output(process):
        remaining = OUTPUT_LIMIT
        while block := process.stdout.read1(4096):
            chunks.append(block[:remaining])
            remaining -= len(block)
            if remaining < 0:
                exceeded.set()
                process.kill()
                return

    prelude = "import json as _rg_json\nPARAMS = _rg_json.loads(" + repr(json.dumps(experiment["params"])) + ")\n"
    try:
        with tempfile.TemporaryFile() as code:
            code.write((prelude + source).encode("utf-8"))
            code.seek(0)
            process = subprocess.Popen(command, stdin=code, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        reader = threading.Thread(target=read_output, args=(process,), daemon=True)
        reader.start()
        try:
            status = process.wait(timeout=20)
            reader.join(2)
            if exceeded.is_set():
                return {"state": "failed", "environment": image_id, "message": "Output limit reached."}
            return {"state": "done" if status == 0 else "failed", "environment": image_id, "exit_code": status,
                    "log": b"".join(chunks).decode("utf-8", "replace")}
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)
            reader.join(2)
            process.stdout.close()
    except (OSError, subprocess.SubprocessError):
        return {"state": "failed", "environment": image_id, "message": "Container runtime failed or timed out."}
    finally:
        try:
            subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5, check=False)
        except (OSError, subprocess.SubprocessError):
            pass

