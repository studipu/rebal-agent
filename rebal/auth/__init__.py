"""인증·권한 (F2).

- principal.py : 지금 요청한 주체(Principal)와 요청별 보관(contextvars)
- policy.py    : 역할별 권한표, 결재 규칙(서비스 계정 금지, 4-eyes)
- accounts.py  : 사용자·비밀번호·로그인 세션·API 토큰
- __main__.py  : 관리 명령 (python -m rebal.auth ...)
"""
