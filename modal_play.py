"""把「真人對戰」部署到 Modal，讓別人（例如老師）用瀏覽器直接玩。

  python -m modal deploy modal_play.py

- 只用 CPU、只開放 Mock 對手（play_server.py --mock-only），不會用到 GPU，也不需要任何 API key。
- 同一個網站也能看「對局回放」和「實驗統計」（會一起上傳 docs/）。
- 沒人連線幾分鐘後會自動關機；有人打開網址時再自動啟動（約 10～20 秒）。
- 所有人的對局都存在同一個 container 的記憶體裡，所以 max_containers=1。
- 更新網頁或對局資料後，重新執行上面的 deploy 指令即可。
"""
import modal

APP_DIR = "/root/app"
IGNORE = ["**/__pycache__/**", "**/*.pyc"]

image = (
    modal.Image.debian_slim(python_version="3.12")
    .add_local_dir("arena", f"{APP_DIR}/arena", ignore=IGNORE)
    .add_local_dir("skills", f"{APP_DIR}/skills")
    .add_local_dir("skills_v2", f"{APP_DIR}/skills_v2")
    .add_local_dir("docs", f"{APP_DIR}/docs")
    .add_local_file("play_server.py", f"{APP_DIR}/play_server.py")
    .add_local_file("main.py", f"{APP_DIR}/main.py")
)

app = modal.App("werewolf-play")


@app.function(image=image, cpu=1, memory=1024, max_containers=1, scaledown_window=5 * 60, timeout=24 * 60 * 60)
@modal.concurrent(max_inputs=100)
@modal.web_server(port=8000, startup_timeout=60)
def serve():
    import subprocess

    subprocess.Popen(
        ["python", "play_server.py", "--mock-only", "--host", "0.0.0.0", "--port", "8000", "--log-dir", "/tmp/logs"],
        cwd=APP_DIR,
    )
