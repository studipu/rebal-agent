"""rebal MCP 서버 (SPEC 13장, 23장). 두 업무 기능과 공통 도구를 MCP 도구로 노출한다.

- 기능 1 리밸런싱: read_portfolio … draft_order_email
- 기능 2 공시 모니터링: fetch_disclosures, analyze_disclosures, draft_briefing
- 공통: get_run_status, export_approved, get_audit_log

실행: uv run python -m rebal_mcp.server   (stdio)
등록: 저장소 루트의 .mcp.json (Claude Code가 프로젝트를 열 때 자동 인식)

의도적으로 없는 도구: approve. 승인은 로그인한 승인자가 화면이나 CLI 에서 한다.

실행 주체 (F2): .env 의 REBAL_AGENT_TOKEN 이 있으면 그 토큰의 서비스 계정 + 책임자(on_behalf_of),
없으면 기본 "에이전트" 서비스 계정. 어느 쪽이든 서버 권한 정책상 결재는 할 수 없다.

한계 (토큰 없는 기본 모드): 로컬 시연용이다. 책임자가 없어서 "누가 에이전트에게 시켰는지"가 기록되지 않고,
따라서 에이전트에게 일을 시킨 승인자가 그 초안을 스스로 결재하는 것을 4-eyes 규칙이 막지 못한다.
에이전트가 한 단계만 다시 실행해도 그 단계의 참여자는 에이전트(사람 아님)로만 남는다.
실제처럼 쓰려면 `python -m rebal.auth create-token --owner <시킨 사람>` 으로 토큰을 발급해 REBAL_AGENT_TOKEN 에 넣는다.
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from rebal.auth import accounts, policy
from rebal.core import tools
from rebal.disclosure import service as disclosure
from rebal.disclosure.dart import DartError
from rebal.rebalancing import service
from rebal.rebalancing.adapters.common import AdapterError

INSTRUCTIONS = """운용사 업무 도구: 리밸런싱 주문(가상 데이터), 관심 종목 공시 모니터링(실제 DART).
- 도구가 돌려준 숫자만 인용하고, 직접 계산·반올림·합산하지 말 것.
- 업무 데이터는 run_id로 연결된다. 주문·공시 내용을 다음 도구에 직접 넘기지 말 것.
- refused=true 응답(한도 위반·검증 실패)은 우회하지 말고 사유를 그대로 보고할 것. 목표 비중이나 설정을 고쳐 다시 돌리지 말 것.
- 승인·발송은 사람의 일이다. 승인 도구는 없다."""

mcp = MCPServer(name="rebal", instructions=INSTRUCTIONS)


_agent_ready = False


def _safe(fn, *args, **kwargs) -> dict:
    global _agent_ready
    try:
        if not _agent_ready:  # 첫 호출 때 한 번: 이 프로세스의 주체를 에이전트 계정으로
            accounts.use_process_account("agent", token_env="REBAL_AGENT_TOKEN")
            _agent_ready = True
        return fn(*args, **kwargs)
    except policy.PermissionDenied as e:
        return {"error": True, "type": "PermissionDenied", "message": str(e)}
    except (FileNotFoundError, KeyError, ValueError, AdapterError, DartError) as e:
        return {"error": True, "type": type(e).__name__, "message": str(e)}


# ---------------- 기능 1: 리밸런싱 ----------------

@mcp.tool()
def read_portfolio(fund_id: str = "all", asof: str | None = None) -> dict:
    """펀드의 보유·현금·NAV와 목표 비중 대비 이탈(drift) 종목을 요약한다. fund_id는 FUND-A 같은 코드 또는 all. asof는 YYYY-MM-DD (생략 시 시연 기준일)."""
    return _safe(service.read_portfolio, fund_id=fund_id, asof=asof)


@mcp.tool()
def compute_rebalance(fund_id: str, asof: str | None = None) -> dict:
    """리밸런싱 주문 후보를 계산해 run으로 저장하고 run_id와 요약을 돌려준다. 이후 도구는 이 run_id를 쓴다."""
    return _safe(service.compute_rebalance, fund_id=fund_id, asof=asof)


@mcp.tool()
def check_compliance(run_id: str) -> dict:
    """run의 주문 후 상태로 한도 규칙(C1 단일종목 비중, C2 회전율, C3 매매금지 종목)을 점검한다."""
    return _safe(service.check_compliance, run_id=run_id)


@mcp.tool()
def validate_orders(run_id: str) -> dict:
    """주문 검증 V1~V6(보유 초과 매도, 수량 단위, 결제일 현금, 금액 재계산, NAV 보존, 이탈 방향)과 효과 지표를 계산한다."""
    return _safe(service.validate_orders, run_id=run_id)


@mcp.tool()
def write_order_sheet(run_id: str) -> dict:
    """한도·검증을 다시 실행해 모두 통과할 때만 주문지 xlsx를 만든다. 실패하면 refused와 사유를 돌려준다."""
    return _safe(service.write_order_sheet, run_id=run_id)


@mcp.tool()
def draft_order_email(run_id: str) -> dict:
    """증권사 주문 메일 초안(.eml, 주문지 첨부)을 만들고 승인 상태를 pending_review로 둔다. 발송하지 않는다."""
    return _safe(service.draft_order_email, run_id=run_id)


# ---------------- 기능 2: 공시 모니터링 ----------------

@mcp.tool()
def fetch_disclosures(date: str | None = None, lookback_days: int = 1) -> dict:
    """config/watchlist.yaml 관심 종목의 DART 공시 목록을 수집해 run으로 저장한다. date는 YYYY-MM-DD(생략 시 오늘), lookback_days일 전부터. 이미 브리핑한 공시는 제외한다."""
    return _safe(disclosure.fetch_disclosures, date=date, lookback_days=lookback_days)


@mcp.tool()
def analyze_disclosures(run_id: str) -> dict:
    """공시를 규칙으로 분류(미분류만 LLM 라벨)하고, 중요 공시는 DART 구조화 API에서 핵심 수치(희석률 등)를 추출한다."""
    return _safe(disclosure.analyze_disclosures, run_id=run_id)


@mcp.tool()
def draft_briefing(run_id: str) -> dict:
    """아침 브리핑 초안(markdown)을 만들고 승인 상태를 pending_review로 둔다. 배포하지 않는다."""
    return _safe(disclosure.draft_briefing, run_id=run_id)


# ---------------- 공통 ----------------

@mcp.tool()
def get_run_status(run_id: str) -> dict:
    """run의 단계별 진행 상태와 승인 상태를 돌려준다."""
    return _safe(tools.get_run_status, run_id=run_id)


@mcp.tool()
def export_approved(run_id: str) -> dict:
    """사람이 승인한 초안만, 승인 후 파일이 바뀌지 않았을 때 outbox/로 복사한다. 실제 발송은 하지 않는다."""
    return _safe(tools.export_approved, run_id=run_id)


@mcp.tool()
def get_audit_log(asof: str | None = None) -> dict:
    """해당 기준일의 도구 호출 기록(누가, 언제, 무엇을, 결과) 요약을 돌려준다."""
    return _safe(tools.get_audit_log, asof=asof)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
