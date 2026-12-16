"""在 Modal 的 GPU 上用 vLLM 架一個 OpenAI 相容的 Qwen3 伺服器，給 Werewolf Arena 呼叫。

第一次使用：
  pip install modal
  modal setup                                   # 登入 Modal（瀏覽器授權）
  modal secret create werewolf-qwen VLLM_API_KEY=<自己想一串亂碼>
  modal deploy modal_qwen.py                    # 部署，終端機會印出網址

再把網址和那串亂碼寫進 .env：
  MODAL_LLM_URL=https://<你的帳號>--werewolf-qwen-serve.modal.run
  MODAL_LLM_KEY=<同一串亂碼>

沒人呼叫 5 分鐘後 GPU 會自動關掉，不會一直計費。換模型：改 MODEL_NAME 後重新 deploy。
"""
import modal

MODEL_NAME = "Qwen/Qwen3-30B-A3B-Instruct-2507-FP8"   # MoE：30B 參數但每字只動用 3B，聰明又快；FP8 約 31GB
GPU = "L40S"                                        # 48GB；L4（24GB）放不下
MAX_MODEL_LEN = 8192                    # 一次呼叫大約 1.5k～3k token，8k 綽綽有餘

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("vllm", "huggingface_hub[hf_transfer]")
    .env({"HF_HUB_ENABLE_HF_TRANSFER": "1"})
)
hf_cache = modal.Volume.from_name("huggingface-cache", create_if_missing=True)
vllm_cache = modal.Volume.from_name("vllm-cache", create_if_missing=True)

app = modal.App("werewolf-qwen")


@app.function(
    image=image,
    gpu=GPU,
    scaledown_window=5 * 60,
    timeout=60 * 60,
    volumes={"/root/.cache/huggingface": hf_cache, "/root/.cache/vllm": vllm_cache},
    secrets=[modal.Secret.from_name("werewolf-qwen")],
)
@modal.concurrent(max_inputs=16)
@modal.web_server(port=8000, startup_timeout=15 * 60)
def serve():
    import os
    import subprocess

    cmd = [
        "vllm", "serve", MODEL_NAME,
        "--host", "0.0.0.0", "--port", "8000",
        "--served-model-name", MODEL_NAME,
        "--max-model-len", str(MAX_MODEL_LEN),
        "--api-key", os.environ["VLLM_API_KEY"],
    ]
    subprocess.Popen(cmd)
