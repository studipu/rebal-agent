"""로컬 웹 화면 실행: uv run python -m rebal.web [--port 8765] [--no-browser]"""

from __future__ import annotations

import argparse
import threading
import webbrowser


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m rebal.web")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()

    import os

    import uvicorn

    os.environ["REBAL_WEB_PORT"] = str(a.port)  # app 이 "자기 주소"(Origin 허용 목록)를 알 수 있게
    url = f"http://127.0.0.1:{a.port}"
    print(f"결재 데스크: {url}  (이 컴퓨터에서만 접속됩니다. 끄려면 Ctrl+C)")
    if not a.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run("rebal.web.app:app", host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
