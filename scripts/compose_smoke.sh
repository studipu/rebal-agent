#!/usr/bin/env bash
# Docker Compose 시연 인스턴스 스모크 확인 (F6). 로그인이 필요한 확인은 하지 않는다 (계정을 만들지 않음).
#
#   bash scripts/compose_smoke.sh            빌드·기동 → 확인 → 그대로 둠
#                                            (주의: 그대로 두면 이 프로젝트의 web 이 127.0.0.1:8080 을 계속 차지한다.
#                                             평소 시연용 docker compose up 과 동시에 못 띄운다. 끝나면
#                                             docker compose -p rebal_smoke down -v 로 정리)
#   bash scripts/compose_smoke.sh --down     확인 뒤 컨테이너와 볼륨까지 지움 (이 프로젝트 이름의 것만)
#
# 환경 변수
#   SMOKE_PROJECT       compose 프로젝트 이름 (기본 rebal_smoke). 평소 쓰는 기본 프로젝트(db·pgdata)와 섞이지 않게 따로 둔다.
#   SMOKE_ENV_FILE      compose 변수 파일 (기본: 임시 파일 → .env 의 비밀값을 쓰지 않는다)
#   SMOKE_DB_PORT       db 를 호스트에 열 포트 (기본 55432 — 개발용 db 가 5432 를 쓰고 있어도 겹치지 않게)
#   SMOKE_NO_BUILD      1 이면 빌드를 건너뛴다 (CI 에서 이미 빌드한 경우)
#   REBAL_CODE_VERSION  빌드할 때 이미지에 넣을 코드 버전 (예: $(git rev-parse HEAD))
#
# 원칙: 확인은 "기대한 값이 실제로 나왔다"를 본다. 명령이 실패하거나 출력이 비면 실패로 친다.
# 필요한 것: docker (compose v2), curl, python3 (헤더·설정 파싱).
set -uo pipefail
cd "$(dirname "$0")/.."

PROJECT="${SMOKE_PROJECT:-rebal_smoke}"
BASE="http://127.0.0.1:8080"
DOWN=0
[[ "${1:-}" == "--down" ]] && DOWN=1

ENV_FILE="${SMOKE_ENV_FILE:-}"
TMP_ENV=""
if [[ -z "$ENV_FILE" ]]; then
  TMP_ENV="$(mktemp)"
  printf 'REBAL_DB_PORT=%s\nREBAL_LLM_DISABLED=1\n' "${SMOKE_DB_PORT:-55432}" > "$TMP_ENV"
  ENV_FILE="$TMP_ENV"
fi
dc() { docker compose -p "$PROJECT" --env-file "$ENV_FILE" "$@"; }

PASS=0
FAIL=0
ok()   { PASS=$((PASS + 1)); echo "  [통과] $1"; }
bad()  { FAIL=$((FAIL + 1)); echo "  [실패] $1"; }
check() { local name="$1"; shift; if "$@"; then ok "$name"; else bad "$name"; fi; }

cleanup() {
  if [[ $DOWN -eq 1 ]]; then
    echo "== 정리: docker compose -p $PROJECT down -v"
    dc down -v --remove-orphans >/dev/null 2>&1
  fi
  [[ -n "$TMP_ENV" ]] && rm -f "$TMP_ENV"
}
trap cleanup EXIT

# --- 도우미 -------------------------------------------------------------
# 응답 헤더 (\r 제거). curl 이 실패하면 빈 출력 + 종료 코드 그대로
headers() { local path="$1"; shift; curl -sS -o /dev/null -D - "$@" "$BASE$path" | tr -d '\r'; }
status()  { local path="$1"; shift; curl -sS -o /dev/null -w '%{http_code}' "$@" "$BASE$path"; }

# 헤더 하나의 값 (이름은 대소문자 무시, 값은 그대로). 같은 이름이 여러 번이면 줄마다 하나씩
header_values() { python3 -I -c '
import sys
name = sys.argv[1].lower()
for line in sys.stdin.read().splitlines():
    k, sep, v = line.partition(":")
    if sep and k.strip().lower() == name:
        print(v.strip())
' "$1"; }

# 서비스의 컨테이너 ID. 없으면 빈 문자열 → 아래 확인들이 실패로 친다
cid() { dc ps -q "$1" 2>/dev/null | head -1; }

# 컨테이너 안에서 uid 를 읽어 "숫자이고 0 이 아님"을 확인
nonroot_uid() {
  local id; id="$(cid "$1")"
  [[ -n "$id" ]] || { echo "    ($1 컨테이너 없음)"; return 1; }
  local u; u="$(docker exec "$id" id -u)" || { echo "    ($1 exec 실패)"; return 1; }
  echo "    $1 uid=$u"
  [[ "$u" =~ ^[0-9]+$ && "$u" != 0 ]]
}

# docker inspect 템플릿 결과 (컨테이너가 없거나 inspect 가 실패하면 return 1)
inspect() {
  local id; id="$(cid "$1")"
  [[ -n "$id" ]] || { echo "    ($1 컨테이너 없음)" >&2; return 1; }
  docker inspect -f "$2" "$id"
}

echo "== 1. 빌드·기동 (프로젝트 $PROJECT)"
if [[ "${SMOKE_NO_BUILD:-0}" != "1" ]]; then
  dc build || { echo "빌드 실패"; exit 1; }
fi
if ! dc up -d --wait --wait-timeout 180; then
  echo "기동 실패 — 상태와 로그:"
  dc ps
  dc logs --tail 80
  exit 1
fi
dc ps --format '  {{.Service}}: {{.State}} {{.Health}} {{.Ports}}'

echo "== 2. web (nginx) 와 React 화면"
check "GET /app/ → 200" test "$(status /app/)" = 200
check "GET /app → 307, Location /app/" bash -c '[[ "$(curl -sS -o /dev/null -w "%{http_code} %{redirect_url}" "$0/app")" == "307 $0/app/" ]]' "$BASE"
check "화면 주소(/app/runs/x) → 200 index.html (SPA fallback)" bash -c '[[ "$(curl -sS -w "\n%{http_code}" "$0/app/runs/x" | tail -1)" == 200 ]] && curl -sS "$0/app/runs/x" | grep -q "<div id=\"root\"" ' "$BASE"
FH="$(headers /app/favicon.svg)"
check "/app/favicon.svg → 200" bash -c '[[ "$(head -1 <<<"$0")" == *" 200"* ]]' "$FH"
check "/app/favicon.svg → Content-Type: image/svg+xml" test "$(header_values content-type <<<"$FH")" = "image/svg+xml"
check "없는 파일(/app/assets/nope.js) → 404" test "$(status /app/assets/nope.js)" = 404
check "숨김 파일(/app/.env) → 404" test "$(status /app/.env)" = 404
check "GET / → 307, Location /app/ (api 로 프록시, F8)" bash -c '[[ "$(curl -sS -o /dev/null -w "%{http_code} %{redirect_url}" "$0/")" == "307 $0/app/" ]]' "$BASE"
check "예전 화면 파일(/static/app.js) → 404 (F8 에서 삭제)" test "$(status /static/app.js)" = 404

echo "== 3. /app 보안 헤더 = rebal/web/app.py APP_SECURITY_HEADERS (값 전체, 양방향)"
EXPECTED_JSON="$(dc exec -T api python -c 'import json; from rebal.web.app import APP_SECURITY_HEADERS as h; print(json.dumps(h))' | tr -d '\r')"
if [[ -z "$EXPECTED_JSON" ]]; then
  bad "APP_SECURITY_HEADERS 를 api 컨테이너에서 읽지 못함"
else
  for path in /app/ /app/runs/x /app/assets/nope.js; do
    H="$(headers "$path")"
    if [[ -z "$H" ]]; then bad "$path 응답 없음"; continue; fi
    # 1) 기대한 헤더마다: 정확히 한 번, 값이 글자 그대로 같음
    # 2) 응답에 있는 보안 헤더(아래 목록)는 모두 기대 목록에 있고 값이 같음 (nginx 에만 있는 헤더가 끼지 않게)
    RESULT="$(python3 -I -c '
import json, sys
expected = {k.lower(): v for k, v in json.loads(sys.argv[1]).items()}
got = {}
for line in sys.argv[2].splitlines()[1:]:
    k, sep, v = line.partition(":")
    if sep:
        got.setdefault(k.strip().lower(), []).append(v.strip())
security = {"content-security-policy", "content-security-policy-report-only", "x-content-type-options", "x-frame-options",
            "referrer-policy", "permissions-policy", "strict-transport-security", "cross-origin-opener-policy",
            "cross-origin-embedder-policy", "cross-origin-resource-policy", "x-xss-protection"}
errors = []
for k, v in expected.items():
    vals = got.get(k, [])
    if vals != [v]:
        errors.append(f"{k}: 기대 {v!r}, 실제 {vals!r}")
for k in sorted(security & set(got) - set(expected)):
    errors.append(f"{k}: 기대 목록에 없는 헤더 {got[k]!r}")
print("OK" if not errors else "\n".join("      " + e for e in errors))
' "$EXPECTED_JSON" "$H")"
    if [[ "$RESULT" == OK ]]; then ok "$path 보안 헤더가 정확히 같음"; else bad "$path 보안 헤더 다름:"; echo "$RESULT"; fi
  done
  check "index.html 은 Cache-Control: no-cache (정확히)" test "$(headers /app/ | header_values cache-control)" = "no-cache"
fi

echo "== 4. 압축: /app 만 gzip, /api 는 압축하지 않음"
ASSET="$(curl -sS "$BASE/app/" | grep -oE '/app/assets/[^"]+\.js' | head -1)"
if [[ -n "$ASSET" ]]; then
  AH="$(headers "$ASSET" -H 'Accept-Encoding: gzip')"
  check "$ASSET → 200 + Content-Encoding: gzip" bash -c '[[ "$(head -1 <<<"$0")" == *" 200"* ]]' "$AH"
  check "  (값 확인)" test "$(header_values content-encoding <<<"$AH")" = gzip
else
  bad "index.html 에서 js 파일을 찾지 못함"
fi
OH="$(headers /api/v1/openapi.json -H 'Accept-Encoding: gzip')"
check "/api/v1/openapi.json → 200" bash -c '[[ "$(head -1 <<<"$0")" == *" 200"* ]]' "$OH"
check "/api/v1/openapi.json 은 Content-Encoding 없음" test -z "$(header_values content-encoding <<<"$OH")"

echo "== 5. 인증·Host·Origin (로그인 없이 확인 가능한 범위)"
ME_H="$(headers /api/v1/auth/me)"
check "/api/v1/auth/me → 401" bash -c '[[ "$(head -1 <<<"$0")" == *" 401"* ]]' "$ME_H"
check "/api/v1/auth/me → Content-Type: application/problem+json" test "$(header_values content-type <<<"$ME_H")" = "application/problem+json"
check "/api/v1 응답 Cache-Control: no-store" test "$(header_values cache-control <<<"$ME_H")" = "no-store"
check "Host: evil.example → 400 (nginx)" test "$(status /api/v1/auth/me -H 'Host: evil.example')" = 400
check "Host: localhost:8080 → 받음 (401)" test "$(status /api/v1/auth/me -H 'Host: localhost:8080')" = 401
WEB_ID="$(cid web)"
api_direct() {  # web 컨테이너에서 api:8000/healthz 로 Host 를 바꿔 직접 → 첫 상태 줄
  [[ -n "$WEB_ID" ]] || return 1
  docker exec "$WEB_ID" sh -c "wget -S -O /dev/null --header 'Host: $1' http://api:8000/healthz 2>&1 | grep -m1 'HTTP/'"
}
check "api 직접 Host: evil.example → 400 (api 자체 검사)" bash -c '[[ "$0" == *" 400"* ]]' "$(api_direct evil.example)"
check "api 직접 Host: 127.0.0.1 → /healthz 200" bash -c '[[ "$0" == *" 200"* ]]' "$(api_direct 127.0.0.1)"
LOGIN_BODY='{"email":"smoke-nobody@example.invalid","password":"not-a-real-password"}'
login_status() { status /api/v1/auth/login -X POST -H 'Content-Type: application/json' -H "Origin: $1" --data "$LOGIN_BODY"; }
check "다른 사이트 Origin 으로 로그인 → 403" test "$(login_status https://evil.example)" = 403
check "공개 주소 Origin(http://127.0.0.1:8080) → Origin 통과, 계정 없음 401" test "$(login_status "$BASE")" = 401
check "공개 주소 Origin(http://localhost:8080) → 401" test "$(login_status http://localhost:8080)" = 401

echo "== 6. DB·워커"
CUR="$(dc exec -T api alembic current 2>/dev/null | tr -d '\r' | tail -1)"
HEAD="$(dc exec -T api alembic heads 2>/dev/null | tr -d '\r' | tail -1)"
echo "    alembic current: ${CUR:-없음} / heads: ${HEAD:-없음}"
check "alembic 버전이 head" bash -c '[[ -n "$0" && "$0" == *"(head)"* && "${0%% *}" == "${1%% *}" ]]' "$CUR" "$HEAD"
DBNAME="$(dc exec -T api python -c 'from sqlalchemy import text
from rebal.db import session
with session.engine().connect() as c: print(c.execute(text("select current_database()")).scalar())' 2>/dev/null | tr -d '\r' | tail -1)"
check "api 가 실제로 쓰는 DB 이름 = rebal_demo (개발용 rebal 아님, 실제: ${DBNAME:-없음})" test "$DBNAME" = rebal_demo
check "worker 실행 중" test "$(inspect worker '{{.State.Running}}')" = true
check "worker healthcheck = healthy (DB 연결)" test "$(inspect worker '{{.State.Health.Status}}')" = healthy
WORKER_ID="$(cid worker)"
check "worker 로그에 '워커 시작' 줄" bash -c '[[ -n "$0" ]] && docker logs "$0" 2>&1 | grep -q "워커 시작"' "$WORKER_ID"
[[ -n "$WORKER_ID" ]] && docker logs "$WORKER_ID" 2>&1 | grep -m1 "워커 시작" | sed 's/^/    /'
check "worker 재시작 0회" test "$(inspect worker '{{.RestartCount}}')" = 0
CV="$(dc exec -T api printenv REBAL_CODE_VERSION | tr -d '\r')"
echo "    이미지 코드 버전(REBAL_CODE_VERSION): ${CV:-없음}"
check "컨테이너 시각대 KST" test "$(dc exec -T api date +%Z | tr -d '\r')" = KST

echo "== 7. SSE (진행 알림) 경로"
NGX="$(dc exec -T web nginx -T 2>/dev/null)"
# nginx -T 출력에서 events location 블록만 괄호를 맞춰 잘라 내고, 그 안의 지시어(주석 제외)를 확인
SSE_BLOCK="$(python3 -I -c '
import re, sys
text = sys.argv[1]
start = text.find("location ~ ^/api/v1/runs/[^/]+/events$ {")
if start < 0:
    sys.exit(1)
i, depth = text.index("{", start), 0
for j in range(i, len(text)):
    if text[j] == "{": depth += 1
    elif text[j] == "}":
        depth -= 1
        if depth == 0:
            break
body = text[i + 1:j]
for line in body.splitlines():
    line = line.split("#", 1)[0].strip()
    if line:
        print(re.sub(r"\s+", " ", line))
' "$NGX")"
echo "$SSE_BLOCK" | sed 's/^/    | /'
check "events 블록: proxy_buffering off;" grep -qx "proxy_buffering off;" <<<"$SSE_BLOCK"
check "events 블록: proxy_pass \$api_upstream;" grep -qx 'proxy_pass $api_upstream;' <<<"$SSE_BLOCK"
check "events 블록: proxy_read_timeout ≥ 600초" bash -c 'v=$(grep -oE "^proxy_read_timeout [0-9]+s;" <<<"$0" | grep -oE "[0-9]+"); [[ -n "$v" && "$v" -ge 600 ]]' "$SSE_BLOCK"
check "events 블록에 gzip 켜짐 없음" bash -c '! grep -q "^gzip on;" <<<"$0" && [[ -n "$0" ]]' "$SSE_BLOCK"
T0=$(date +%s)
SSE_CODE="$(status /api/v1/runs/smoke-none/events -N -H 'Accept: text/event-stream' --max-time 10)"
T1=$(date +%s)
check "events 경로가 바로 응답 (로그인 없음 → 401, $((T1 - T0))초)" bash -c '[[ "$0" == 401 && "$1" -le 3 ]]' "$SSE_CODE" "$((T1 - T0))"
echo "    (로그인한 상태에서 첫 이벤트가 버퍼링 없이 오는지는 사람이 확인 — README Docker 절)"

echo "== 8. 비루트 실행·포트·마운트"
check "api 비루트 (uid 숫자·0 아님)" nonroot_uid api
check "worker 비루트 (uid 숫자·0 아님)" nonroot_uid worker
web_nonroot() {
  [[ -n "$WEB_ID" ]] || return 1
  local users; users="$(docker exec "$WEB_ID" ps -o user=,args=)" || return 1
  local nginx_lines; nginx_lines="$(grep 'nginx:' <<<"$users")"
  echo "$nginx_lines" | awk '{print "    " $0}' | sort | uniq -c | sed 's/^/  /' | head -3
  # nginx 프로세스(master·worker)가 있고, 모두 nginx 사용자
  [[ -n "$nginx_lines" ]] && grep -q 'master process' <<<"$nginx_lines" && ! awk '{print $1}' <<<"$nginx_lines" | grep -vqx nginx
}
check "web 비루트 (nginx master·worker 모두 nginx 사용자)" web_nonroot
check "api 는 호스트에 포트를 열지 않음 (PortBindings 비어 있음)" test "$(inspect api '{{json .HostConfig.PortBindings}}')" = "{}"
check "worker 도 호스트 포트 없음" test "$(inspect worker '{{json .HostConfig.PortBindings}}')" = "{}"
check "web 은 127.0.0.1:8080 에만" test "$(inspect web '{{json .HostConfig.PortBindings}}')" = '{"8080/tcp":[{"HostIp":"127.0.0.1","HostPort":"8080"}]}'
check "db 는 127.0.0.1 에만" bash -c '[[ "$0" =~ ^\{\"5432/tcp\":\[\{\"HostIp\":\"127\.0\.0\.1\",\"HostPort\":\"[0-9]+\"\}\]\}$ ]]' "$(inspect db '{{json .HostConfig.PortBindings}}')"
mounts_ok() {  # 마운트가 named volume 하나(/data)뿐 — 호스트 폴더(bind, 특히 state/) 없음
  local m; m="$(inspect "$1" '{{range .Mounts}}{{.Type}} {{.Destination}}{{"\n"}}{{end}}')" || return 1
  m="$(sed '/^$/d' <<<"$m")"
  echo "    $1 마운트: $(tr '\n' ';' <<<"$m")"
  [[ "$m" == "volume /data" ]]
}
check "api 마운트 = 볼륨 /data 하나 (bind 마운트 없음)" mounts_ok api
check "worker 마운트 = 볼륨 /data 하나 (bind 마운트 없음)" mounts_ok worker
check "web 마운트 없음" test -z "$(inspect web '{{range .Mounts}}{{.Type}} {{.Source}}{{end}}')"

hardened() {  # 설정(inspect)과 실제 프로세스 상태(/proc/1/status) 둘 다
  local so cd id st
  so="$(inspect "$1" '{{json .HostConfig.SecurityOpt}}')" || return 1
  cd="$(inspect "$1" '{{json .HostConfig.CapDrop}}')" || return 1
  id="$(cid "$1")"
  st="$(docker exec "$id" cat /proc/1/status)" || return 1
  echo "    $1: SecurityOpt=$so CapDrop=$cd $(grep -E '^(NoNewPrivs|CapEff)' <<<"$st" | tr -s '\t\n' '  ')"
  [[ "$so" == *'"no-new-privileges:true"'* && "$cd" == '["ALL"]' ]] \
    && grep -qE '^NoNewPrivs:[[:space:]]+1$' <<<"$st" && grep -qE '^CapEff:[[:space:]]+0+$' <<<"$st"
}
check "api: no-new-privileges + 특수 권한 모두 뺌 (실제 CapEff 0)" hardened api
check "worker: no-new-privileges + 특수 권한 모두 뺌" hardened worker
check "web: no-new-privileges + 특수 권한 모두 뺌" hardened web
check "web: 읽기 전용 파일 시스템" test "$(inspect web '{{.HostConfig.ReadonlyRootfs}}')" = true
check "web: /tmp 만 tmpfs" bash -c '[[ "$0" == "map[/tmp:]" ]]' "$(inspect web '{{.HostConfig.Tmpfs}}')"
check "web: 실제로 쓰기 막힘 (/srv/www 에 파일 만들기 실패)" bash -c '[[ -n "$0" ]] && ! docker exec "$0" touch /srv/www/app/x 2>/dev/null' "$WEB_ID"

echo "== 9. 이미지에 비밀·사용자 데이터 없음"
check "rebal-api 이미지: .env·state·outputs·outbox·data·.git·tests 없음" \
  docker run --rm --entrypoint sh rebal-api:local -c \
  'cd /app || exit 1; for p in .env state outputs outbox inbox data .git tests docs; do [ ! -e "$p" ] || { echo "    있음: $p"; exit 1; }; done; out=$(find / -xdev -name .env -not -path "/proc/*" 2>/dev/null); [ -z "$out" ]'
check "rebal-web 이미지: 화면 파일 있음, .env·소스맵·node_modules 없음" \
  docker run --rm --entrypoint sh rebal-web:local -c \
  '[ -f /srv/www/app/index.html ] || exit 1; out=$(find / -xdev \( -name .env -o -name "*.map" -o -name node_modules \) -not -path "/proc/*" 2>/dev/null); [ -z "$out" ]'

# 숨김 파일(.으로 시작)은 정당한 예외 없이 0개여야 한다 (.omc·.gitignore·.DS_Store 같은 도구 파일이 섞이지 않게)
HIDDEN_API="$(docker run --rm --entrypoint sh rebal-api:local -c 'find /app -name ".*" 2>/dev/null; echo "exit=$?"')"
check "rebal-api 이미지: /app 아래 숨김 파일 0개" test "$HIDDEN_API" = "exit=0"
[[ "$HIDDEN_API" != "exit=0" ]] && sed 's/^/      /' <<<"$HIDDEN_API"
HIDDEN_WEB="$(docker run --rm --entrypoint sh rebal-web:local -c 'find /srv/www /usr/share/nginx/html -name ".*" 2>/dev/null; echo "exit=$?"')"
check "rebal-web 이미지: 화면 폴더(/srv/www, nginx html) 숨김 파일 0개" test "$HIDDEN_WEB" = "exit=0"
[[ "$HIDDEN_WEB" != "exit=0" ]] && sed 's/^/      /' <<<"$HIDDEN_WEB"

echo
echo "== 결과: 통과 $PASS, 실패 $FAIL"
if [[ $FAIL -ne 0 ]]; then
  echo "-- 최근 로그 --"
  dc logs --tail 40
  exit 1
fi
