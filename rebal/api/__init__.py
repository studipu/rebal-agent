"""API v1 (F3). 설계: docs/fullstack_design.md 6장.

- routers/ : HTTP 입출력만 (입력 확인, 누구인지 주입, 업무 함수 호출, 응답 모양으로 바꾸기)
- schemas/ : 요청·응답 모양 (pydantic) → OpenAPI 문서(/api/v1/openapi.json) → F5 에서 TypeScript 타입 생성
- deps.py  : 인증 (세션 쿠키 + CSRF + Origin, 또는 Bearer 토큰)
- errors.py: 오류 형식 하나로 (application/problem+json)
- views.py : 조회 화면에 줄 내용 조립 (읽기 전용)
"""
