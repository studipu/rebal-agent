# 공개 시연 서버 운영 안내 (AWS Lightsail)

> 배포 계획 2단계 산출물 (2026-12-20). 계획과 공개 시연 모드 설정은 [deploy_plan.md](deploy_plan.md).
> 이 문서의 명령은 **사람이 서버에서** 실행한다. 계정 만들기와 결재는 특히 사람만 한다.

구성: Lightsail 서버 1대 (서울, 2GB) + Docker Compose 서비스 5개

```
인터넷 ─443─▶ caddy (HTTPS 인증서 자동) ─▶ web (nginx: 화면, 요청 횟수 제한) ─▶ api (FastAPI)
                                                                              worker (매일 07:30·18:30 공시 수집·요약)
                                                                              db (PostgreSQL, 밖으로 안 열림)
```

공개 서버에서만 쓰는 파일: `docker-compose.prod.yml`(덧씌우기), `docker/Caddyfile`, `.env.prod.example`, `scripts/demo_prepare.sh`.
아래 명령에서 `dc` 는 이것의 줄임이다. 서버에서 한 번 정해 둔다.

```bash
echo 'dc() { docker compose -f docker-compose.yml -f docker-compose.prod.yml "$@"; }' >> ~/.bashrc && source ~/.bashrc
```

---

## 1. Lightsail 서버 만들기 (콘솔에서)

1. Lightsail → 인스턴스 생성
   - 위치: **서울 (ap-northeast-2)**. 해외 서버는 OpenDART 가 막는 사례가 있다
   - 플랫폼 Linux/Unix, 블루프린트 **OS 만 → Ubuntu 24.04 LTS**
   - 요금제: **2GB 메모리 (월 약 12달러, IPv4 포함)**
   - SSH 키: 기본 키를 내려받거나 내 키를 올린다
2. **고정 IP** 를 만들어 이 인스턴스에 붙인다 (다시 켜도 IP 가 바뀌지 않게. 붙어 있으면 무료)
3. **네트워킹 → 방화벽(IPv4·IPv6 모두)**: 22(SSH, 가능하면 내 IP 만), 80, 443 만 남기고 나머지는 지운다
4. (권장) 결제 경보: AWS 결제 콘솔에서 예산 알림을 월 15달러로

## 2. 서버 기본 준비 (SSH 로 접속해서)

```bash
# 보안 업데이트 자동
sudo apt-get update && sudo apt-get -y upgrade
sudo apt-get -y install unattended-upgrades && sudo dpkg-reconfigure -f noninteractive unattended-upgrades

# 임시 메모리(swap) 2GB — 서버에서 화면을 빌드할 때 2GB 로는 모자랄 수 있다
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

# Docker (공식 저장소)
curl -fsSL https://get.docker.com -o get-docker.sh && less get-docker.sh   # 내용을 읽고
sudo sh get-docker.sh && sudo usermod -aG docker "$USER" && newgrp docker
docker compose version   # 2.24 이상이어야 한다 (prod 설정의 !reset 문법)
```

## 3. DART 접속부터 시험 (중요)

해외 업체의 서울 데이터센터도 막힐 가능성이 있으니 **다른 일을 하기 전에** 확인한다. 키가 명령 기록에 남지 않게 입력받는다.

```bash
read -rs -p "DART 키: " K; echo
curl -s "https://opendart.fss.or.kr/api/list.json?crtfc_key=$K&page_count=1" | head -c 200; echo
unset K
```

- `"status":"000"` → 정상, 계속
- `"status":"012"` (접근할 수 없는 IP) → 이 서버에서는 공시를 받을 수 없다. 인스턴스를 지우면(시간 단위 과금) 거의 비용 없이 멈출 수 있다. 다른 업체를 다시 정한다.

## 4. 도메인

둘 중 하나. DNS 가 서버 고정 IP 를 가리켜야 HTTPS 인증서가 나온다.

- **무료 하위 도메인 (DuckDNS 등)**: 사이트에서 이름을 만들고 IP 를 고정 IP 로 적는다 (예: `rebal-demo.duckdns.org`)
- **산 도메인**: DNS 에 A 레코드(그리고 IPv6 를 쓰면 AAAA)로 고정 IP 를 적는다

확인: `dig +short <도메인>` 이 고정 IP 를 보여야 한다.

## 5. 코드 받고 설정하기

저장소가 비공개라 서버 전용 **읽기 전용 배포 키**를 쓴다.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/rebal_deploy -N "" -C "rebal-demo-server"
cat ~/.ssh/rebal_deploy.pub
# → GitHub 저장소 Settings → Deploy keys → Add deploy key 에 붙여 넣는다 ("Allow write access" 는 끈다)
cat >> ~/.ssh/config <<'EOF'
Host github-rebal
  HostName github.com
  IdentityFile ~/.ssh/rebal_deploy
EOF
git clone git@github-rebal:studipu/rebal-agent.git && cd rebal-agent

cp .env.prod.example .env && chmod 600 .env
openssl rand -base64 24    # 이 값을 REBAL_DB_PASSWORD 에
nano .env                  # REBAL_DOMAIN, REBAL_DB_PASSWORD, DART_API_KEY, ANTHROPIC_API_KEY 채우기
```

- `ANTHROPIC_API_KEY` 는 **공개용으로 새로 만든 키**를 쓰고, Claude Console 에서 그 키(또는 작업 공간)에 월 사용 한도를 건다.
- `.env` 는 서버에만 있다. 저장소·채팅에 붙여 넣지 않는다.

## 6. 띄우기와 시연 데이터

```bash
export REBAL_CODE_VERSION=$(git rev-parse --short HEAD)
dc up -d --build          # 처음엔 빌드로 몇 분. 빈 값이 있으면 시작하지 않고 무엇이 빠졌는지 알려 준다
dc ps                     # caddy·web·api·worker·db 가 Up (healthy)
```

이 시점에 `https://<도메인>/app/` 은 열리지만 둘러보기는 "계정이 준비되지 않았습니다"(503)가 정상이다.

### 6-1. 시연 계정 만들기 (사람이)

```bash
dc run --rm api python -m rebal.auth seed-demo
dc exec api cat /data/state/demo_credentials.txt    # 비밀번호 확인 (화면에만, 어디에도 붙여 넣지 않는다)
```

### 6-2. 공시·리밸런싱 초안

```bash
bash scripts/demo_prepare.sh     # 공시 7일치 + 원문·요약 (Claude 비용 1달러 안팎) + FUND-A·B·C 초안
```

### 6-3. 결재 사례 (사람이)

스크립트 끝에 나온 run_id 로, 작성자와 **다른** 승인자가 결재한다.

```bash
dc exec api python -m rebal.approval approve <FUND-A run_id> --email seungin@demo.local --comment "시연: 승인"
dc exec api python -m rebal.approval reject  <FUND-B run_id> --email geomto@demo.local  --comment "시연: 현금 비중 재확인"
```

공개 시연 모드에서는 화면으로 결재할 수 없으므로(비밀번호 로그인 꺼짐) 결재는 이렇게 서버에서만 한다.

## 7. 공개 전 확인

내 컴퓨터에서 (도메인을 `D` 에 넣고):

```bash
D=https://<도메인>
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://${D#https://}/app/   # 308 → https
curl -sI $D/app/ | grep -i strict-transport                                          # HSTS 있음
curl -s $D/api/v1/auth/mode                                                          # {"public_demo":true}
curl -s -o /dev/null -w '%{http_code}\n' -X POST -H "Origin: $D" -H 'Content-Type: application/json' -d '{}' $D/api/v1/runs   # 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST -H "Origin: $D" -H 'Content-Type: application/json' -d '{"email":"a@b.c","password":"x"}' $D/api/v1/auth/login   # 403
nc -z -w 3 ${D#https://} 5432 && echo "5432 열림 — 문제!" || echo "5432 닫힘"
nc -z -w 3 ${D#https://} 8080 && echo "8080 열림 — 문제!" || echo "8080 닫힘"
```

브라우저: 둘러보기 → 위쪽 "공개 시연 · 읽기 전용" 안내 → 펀드 공시·요약·근거 → 결재함의 승인 도장·반려 사유 → 실행 기록.
2026-12-20 에 같은 구성을 내 컴퓨터(도메인 localhost)에서 띄워 위 항목과 요청 횟수 제한(429), 실제 접속자 IP 로 세는지를 확인했다 (DEVLOG).

## 8. 운영

| 일 | 방법 |
|---|---|
| 상태 보기 | `dc ps`, `dc logs --tail 100 worker` (예약 수집), 화면 펀드 공시 위쪽 "마지막 업데이트" |
| 가동 감시 | 무료 감시 서비스(UptimeRobot 등)에 `https://<도메인>/healthz` 를 5분 간격으로 등록 → 죽으면 메일 |
| 백업 (하루 한 번) | `crontab -e` 에: `0 4 * * * cd ~/rebal-agent && docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T db pg_dump -U rebal rebal_demo \| gzip > ~/backups/rebal_$(date +\%F).sql.gz && find ~/backups -name 'rebal_*' -mtime +7 -delete` (먼저 `mkdir -p ~/backups`) |
| 업데이트 | `git pull && export REBAL_CODE_VERSION=$(git rev-parse --short HEAD) && dc up -d --build` (api 가 시작하며 DB 구조를 최신으로) |
| 되돌리기 | `git checkout <이전 커밋> && dc up -d --build`. DB 구조가 바뀐 업데이트였다면 백업으로 되돌린다: `gunzip -c ~/backups/<파일> \| dc exec -T db psql -U rebal rebal_demo` (비운 DB 에) |
| 비용 확인 | Lightsail 월 12달러 고정 + Claude Console 사용량. 앱 안에서도 `REBAL_LLM_MONTHLY_TOKEN_CAP` 에서 요약이 멈춘다 |
| 잠시 멈춤 | `dc stop` (데이터 유지). 다시: `dc start`. 서버 자체를 끄면 Lightsail 요금은 계속 나간다 |
| 완전히 내림 | Lightsail 인스턴스·고정 IP 삭제 (고정 IP 는 붙어 있지 않으면 요금이 나간다), Claude 공개용 키 폐기, GitHub 배포 키 삭제 |

## 9. 주의

- `dc down -v` 는 DB·인증서 볼륨까지 지운다. 인증서는 다시 받을 수 있지만 발급 횟수 제한이 있으니 쓰지 않는다.
- `REBAL_DB_PASSWORD` 는 처음 DB 를 만들 때만 적용된다. 바꾸려면 DB 안에서 비밀번호를 바꾼 뒤 `.env` 를 맞춘다.
- 공개 시연 서버는 MCP(에이전트) 연결을 받지 않는다 (API 토큰 403).
