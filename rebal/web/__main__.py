"""로컬 웹 화면 실행: uv run python -m rebal.web [--port 8765] [--no-browser] [--no-worker] [--no-schedule]

F3: 실행 요청은 작업 큐에 들어가고 워커가 처리한다. 로컬에서 따로 워커를 켜지 않아도 되게,
기본으로 이 프로세스 안에 워커 스레드 하나를 띄운다 (평일 07:30 공시 브리핑 예약 포함).
- --no-worker   : 워커를 띄우지 않는다 (python -m rebal.jobs worker 를 따로 켤 때)
- --no-schedule : 워커는 띄우되 아침 브리핑 예약은 끈다
F6 에서 워커는 별도 컨테이너로 분리한다.
"""

from __future__ import annotations

import argparse
import threading
import webbrowser


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m rebal.web")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-worker", action="store_true", help="같은 프로세스 안의 작업 워커를 띄우지 않는다")
    ap.add_argument("--no-schedule", action="store_true", help="평일 07:30 공시 브리핑 예약을 끈다")
    a = ap.parse_args()

    import logging
    import os

    import uvicorn

    os.environ["REBAL_WEB_PORT"] = str(a.port)  # app 이 "자기 주소"(Origin 허용 목록)를 알 수 있게
    url = f"http://127.0.0.1:{a.port}"
    print(f"결재 데스크: {url}  (이 컴퓨터에서만 접속됩니다. 끄려면 Ctrl+C)")
    stop = None
    if not a.no_worker:
        from ..jobs.worker import start_thread

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        logging.getLogger("alembic").setLevel(logging.WARNING)  # DB 구조 확인 기록은 생략
        _, stop = start_thread(with_schedule=not a.no_schedule)
        print("작업 워커: 이 프로세스 안에서 실행 중" + ("" if not a.no_schedule else " (아침 브리핑 예약 꺼짐)"))
    if not a.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        uvicorn.run("rebal.web.app:app", host="127.0.0.1", port=a.port, log_level="warning")
    finally:
        if stop is not None:
            stop.set()  # 지금 하던 작업을 마치면 멈춘다 (데몬 스레드라 프로세스 종료를 막지 않음)


if __name__ == "__main__":
    main()
