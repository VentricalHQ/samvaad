"""Runs the agent scenarios (evals/agent_scenarios.yaml) against several local models, one after another, and prints a comparison table.

    python scripts/agent_bake_off.py                                  # the default list
    python scripts/agent_bake_off.py mlx-community/Qwen3-4B-4bit      # just these

Each model is served by mlx_lm.server on a port of its own turn (one at a time, so a 16 GB Mac holds it), warmed up, scored, and shut down. The first run of a model
downloads it (a few GB). Results go to evals/agent_results/<name>.json. The paid reference (Sarvam) is run separately with its own cap:
python -m voice_agent.evals.agent_eval --name sarvam-105b --backend sarvam --max-inr 8 --out evals/agent_results/sarvam-105b.json

The MLX interpreter is MLX_PYTHON (default: the platform's .venv-mlx).
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MLX_PYTHON = os.environ.get("MLX_PYTHON", "/Users/ashwinpandey/sse/platform/.venv-mlx/bin/python")
PORT = int(os.environ.get("BAKE_OFF_PORT", "8092"))
DEFAULT_MODELS = ["mlx-community/Qwen3-1.7B-4bit", "mlx-community/Qwen3-4B-4bit", "mlx-community/gemma-3-4b-it-4bit", "mlx-community/Llama-3.2-3B-Instruct-4bit",
                  "mlx-community/Phi-4-mini-instruct-4bit", "mlx-community/sarvam-1-4bit"]


def name_of(repo: str) -> str:
    return repo.split("/")[-1].replace("-4bit", "").lower()


def up(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=3):
            return True
    except Exception:  # noqa: BLE001
        return False


def serve(repo: str, wait_s: int = 1500) -> subprocess.Popen:
    cmd = [MLX_PYTHON, "-m", "mlx_lm.server", "--model", repo, "--host", "127.0.0.1", "--port", str(PORT), "--temp", "0.3", "--max-tokens", "300",
           "--chat-template-args", '{"enable_thinking": false}']
    proc = subprocess.Popen(cmd, stdout=open(f"/tmp/bake_off_{name_of(repo)}.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
    t0 = time.time()
    while time.time() - t0 < wait_s:
        if proc.poll() is not None:
            raise RuntimeError(f"{repo}: the server stopped ({proc.returncode}); see /tmp/bake_off_{name_of(repo)}.log")
        if up(PORT):
            break
        time.sleep(3)
    else:
        raise RuntimeError(f"{repo}: the server did not come up in {wait_s}s")
    body = json.dumps({"messages": [{"role": "user", "content": "नमस्ते"}], "max_tokens": 8}).encode()  # warm-up: the first request is slow
    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions", data=body, headers={"Content-Type": "application/json"}), timeout=1500).read()  # the server answers /v1/models before the weights are downloaded and loaded
    return proc


def stop(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=20)
    except Exception:  # noqa: BLE001
        pass


def main(models: list[str]) -> int:
    from voice_agent.evals import agent_eval

    out_dir = ROOT / "evals" / "agent_results"
    done = []
    for repo in models:
        name = name_of(repo)
        print(f"\n=== {repo} ===", flush=True)
        if up(PORT):
            raise SystemExit(f"port {PORT} is already in use: stop that server first")
        proc = None
        try:
            proc = serve(repo)
            agent_eval.main(["--name", name, "--backend", "local", "--url", f"http://127.0.0.1:{PORT}", "--out", str(out_dir / f"{name}.json")])
            done.append(out_dir / f"{name}.json")
        except Exception as exc:  # noqa: BLE001 (one model that will not load must not stop the others)
            print(f"{repo}: skipped: {exc}", flush=True)
        finally:
            if proc is not None:
                stop(proc)
    if done:
        print("\n" + agent_eval.compare_table(done))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or DEFAULT_MODELS))
