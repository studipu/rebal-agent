"""PostgreSQL 시험 DB 안전망 (F8): 시험은 DB 를 비우므로 _test 로 끝나는 DB 만 허용한다."""
import pytest
from conftest import pg_test_db_problem

PG = "postgresql+psycopg://rebal:rebal@localhost:5432/"


@pytest.mark.parametrize("url", [None, "", "sqlite:///x.db", PG + "rebal_test", PG + "rebal_lead_test",
                                 PG + "rebal_test?sslmode=disable&connect_timeout=5"])
def test_allowed(url):
    assert pg_test_db_problem(url, {}) is None


@pytest.mark.parametrize("url", [PG + "rebal", PG + "rebal_demo", PG + "rebal_e2e", PG + "rebal_testing",
                                 "postgresql+psycopg://rebal:rebal@/rebal_test",  # host 없음 → 소켓·환경으로 정해짐
                                 PG + "rebal_test?service=prod", PG + "rebal_test?dbname=rebal"])
def test_refused(url):
    assert pg_test_db_problem(url, {})


@pytest.mark.parametrize("key", ["PGDATABASE", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"])
def test_refused_when_libpq_env_could_redirect(key):
    assert pg_test_db_problem(PG + "rebal_test", {key: "x"})
