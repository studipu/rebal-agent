"""작업 큐와 워커 (F3). 설계: docs/fullstack_design.md 5장.

- queue.py    : jobs 표 다루기 (넣기, 한 워커만 가져가기, 살아 있음 표시, 끝내기, 다시 시도, 되살리기), 시계 now()
- service.py  : 실행 요청 (권한·입력 확인 → run 자리 예약 → 큐에 넣기). API 와 예약이 부른다
- pipeline.py : 작업 하나를 단계 순서대로 실행 (요청자의 이름으로)
- worker.py   : 반복해서 가져가 실행 (run_once = 한 번 돌기)
- schedule.py : 매일 07:30·18:30 시장 전체 공시 수집 예약 (tick)
"""

from .schedule import tick
from .worker import run_once

__all__ = ["run_once", "tick"]
