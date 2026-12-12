"""로컬 웹 화면 실행: uv run python -m rebal.web [--host 127.0.0.1] [--port 8765] [--no-browser] [--no-worker] [--no-schedule]

F3: 실행 요청은 작업 큐에 들어가고 워커가 처리한다. 로컬에서 따로 워커를 켜지 않아도 되게,
기본으로 이 프로세스 안에 워커 스레드 하나를 띄운다 (평일 07:30 공시 브리핑 예약 포함).
- --no-worker   : 워커를 띄우지 않는다 (python -m rebal.jobs worker 를 따로 켤 때). 예약도 함께 꺼진다
- --no-schedule : 워커는 띄우되 아침 브리핑 예약은 끈다
- --host        : 여는 주소. 기본 127.0.0.1 (이 컴퓨터에서만). Docker 컨테이너 안에서는 0.0.0.0 으로 열고
                  호스트에는 nginx 만 127.0.0.1:8080 으로 낸다 (F6). 이때는 브라우저를 열지 않는다.
                  브라우저가 보는 공개 주소는 REBAL_PUBLIC_ORIGINS 로 알려 준다 (Origin 허용 목록, rebal/api/deps.py).
                  127.0.0.1·localhost 가 아닌 주소는 REBAL_IN_CONTAINER=1 일 때만 받는다 (Dockerfile 이 넣는다).
                  컨테이너 밖에서 0.0.0.0 으로 열면 같은 네트워크(LAN)의 다른 컴퓨터가 접속할 수 있고,
                  Host 검사는 브라우저 공격 방어용이라 이걸 막아 주지 못하기 때문이다.
                  (::1 은 Host 허용 목록에 없어 접속이 거절되므로 받지 않는다)
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser

LOOPBACK = {"127.0.0.1", "localhost"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebal.web")
    ap.add_argument("--host", default="127.0.0.1", help="여는 주소 (기본 127.0.0.1. 컨테이너 안에서는 0.0.0.0)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-worker", action="store_true", help="같은 프로세스 안의 작업 워커를 띄우지 않는다")
    ap.add_argument("--no-schedule", action="store_true", help="평일 07:30 공시 브리핑 예약을 끈다")
    a = ap.parse_args(argv)
    if a.host not in LOOPBACK and os.environ.get("REBAL_IN_CONTAINER") != "1":
        print(f"--host {a.host} 는 컨테이너 안에서만 쓸 수 있습니다 (REBAL_IN_CONTAINER=1). "
              "이 컴퓨터에서 바로 띄울 때는 --host 127.0.0.1 (기본값) 을 쓰세요. "
              "다른 주소로 열면 같은 네트워크의 다른 컴퓨터가 접속할 수 있습니다.", file=sys.stderr)
        return 2

    import logging

    import uvicorn

    os.environ["REBAL_WEB_PORT"] = str(a.port)  # app 이 "자기 주소"(Origin 허용 목록)를 알 수 있게
    local = a.host in LOOPBACK
    url = f"http://127.0.0.1:{a.port}/app/"  # 화면은 React (/app/). / 도 여기로 보낸다
    if local:
        print(f"결재 데스크: {url}  (이 컴퓨터에서만 접속됩니다. 끄려면 Ctrl+C)")
    else:
        print(f"API·화면 서버: {a.host}:{a.port} 에서 대기 (컨테이너 내부용. 브라우저는 앞단 nginx 주소로 접속)")
        if not os.environ.get("REBAL_PUBLIC_ORIGINS", "").strip():
            print("경고: REBAL_PUBLIC_ORIGINS 가 비어 있습니다. 화면에서 보내는 요청이 Origin 검사에서 거절될 수 있습니다.")
    stop = None
    if not a.no_worker:
        from ..jobs.worker import start_thread

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        logging.getLogger("alembic").setLevel(logging.WARNING)  # DB 구조 확인 기록은 생략
        _, stop = start_thread(with_schedule=not a.no_schedule)
        print("작업 워커: 이 프로세스 안에서 실행 중" + ("" if not a.no_schedule else " (아침 브리핑 예약 꺼짐)"))
    else:
        print("작업 워커: 이 프로세스에서는 띄우지 않음 (예약도 꺼짐. python -m rebal.jobs worker 가 맡는다)")
    if local and not a.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        uvicorn.run("rebal.web.app:app", host=a.host, port=a.port, log_level="warning")
    finally:
        if stop is not None:
            stop.set()  # 지금 하던 작업을 마치면 멈춘다 (데몬 스레드라 프로세스 종료를 막지 않음)
    return 0


if __name__ == "__main__":
    sys.exit(main())
