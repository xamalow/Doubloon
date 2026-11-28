"""Hosted mode guard (W2-22, gateway/hosting.py): a public gateway never starts with open owner routes."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from gateway import hosting

REPO_ROOT = Path(__file__).resolve().parents[2]
STRONG = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0"  # 40 hex characters, no placeholder word


def hosted_env(**overrides) -> dict:
    env = {
        "DOUBLOON_HOSTED": "1",
        "BANK_OWNER_TOKEN": STRONG + "01",
        "PUBLISHER_OWNER_TOKEN": STRONG + "02",
        "BUYER_OWNER_TOKEN": STRONG + "03",
        "JWT_SECRET": STRONG + "04",
        "CORS_ORIGINS": "https://doubloon.example.org",
    }
    env.update(overrides)
    return env


def test_not_hosted_means_no_check():
    assert hosting.hosted_config_problems({}) == []
    assert hosting.hosted_config_problems({"DOUBLOON_HOSTED": "0", "CORS_ORIGINS": "*"}) == []
    hosting.enforce_hosted_config({"DOUBLOON_HOSTED": ""})  # no raise


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_hosted_flag_values(value):
    assert hosting.is_hosted({"DOUBLOON_HOSTED": value})


def test_complete_hosted_config_passes():
    assert hosting.hosted_config_problems(hosted_env()) == []
    hosting.enforce_hosted_config(hosted_env())


@pytest.mark.parametrize("var", hosting.OWNER_TOKEN_VARS)
def test_missing_owner_token_is_refused(var):
    problems = hosting.hosted_config_problems(hosted_env(**{var: ""}))
    assert len(problems) == 1 and problems[0].startswith(f"{var} is empty")


def test_every_owner_route_token_is_required():
    """BANK (bank/router.py), PUBLISHER (shared/owner.publisher_only), BUYER (gateway/routers/buyer.py)."""
    assert set(hosting.OWNER_TOKEN_VARS) == {"BANK_OWNER_TOKEN", "PUBLISHER_OWNER_TOKEN", "BUYER_OWNER_TOKEN"}
    env = {"DOUBLOON_HOSTED": "1", "JWT_SECRET": STRONG}
    problems = hosting.hosted_config_problems(env)
    for var in hosting.OWNER_TOKEN_VARS:
        assert any(p.startswith(f"{var} is empty") for p in problems)


@pytest.mark.parametrize("token,reason", [
    ("short-token", "shorter than"),
    ("x" * 40, "too few distinct"),
    ("change-me-please-0123456789abcdefghijkl", "placeholder"),
])
def test_weak_owner_token_is_refused(token, reason):
    problems = hosting.hosted_config_problems(hosted_env(BANK_OWNER_TOKEN=token))
    assert len(problems) == 1 and "BANK_OWNER_TOKEN" in problems[0] and reason in problems[0]


def test_rotation_list_checks_every_token():
    assert hosting.hosted_config_problems(hosted_env(BUYER_OWNER_TOKEN=f"{STRONG}aa,{STRONG}bb")) == []
    problems = hosting.hosted_config_problems(hosted_env(BUYER_OWNER_TOKEN=f"{STRONG}aa,old"))
    assert problems == ["BUYER_OWNER_TOKEN (token 2) is shorter than 32 characters"]


@pytest.mark.parametrize("secret", ["", "short", "test-secret-not-for-production-use-0123456789"])
def test_weak_or_example_jwt_secret_is_refused(secret):
    problems = hosting.hosted_config_problems(hosted_env(JWT_SECRET=secret))
    assert len(problems) == 1 and problems[0].startswith("JWT_SECRET")


def test_events_ingest_token_optional_but_strong_when_set():
    assert hosting.hosted_config_problems(hosted_env(EVENTS_INGEST_TOKEN="")) == []
    assert hosting.hosted_config_problems(hosted_env(EVENTS_INGEST_TOKEN=STRONG)) == []
    problems = hosting.hosted_config_problems(hosted_env(EVENTS_INGEST_TOKEN="ingest"))
    assert len(problems) == 1 and problems[0].startswith("EVENTS_INGEST_TOKEN")


def test_wildcard_cors_is_refused():
    problems = hosting.hosted_config_problems(hosted_env(CORS_ORIGINS="https://a.example, *"))
    assert problems == ["CORS_ORIGINS is '*': list the frontend origins (https://...) instead"]


def test_enforce_lists_every_problem():
    with pytest.raises(RuntimeError) as e:
        hosting.enforce_hosted_config({"DOUBLOON_HOSTED": "1", "CORS_ORIGINS": "*"})
    text = str(e.value)
    for needle in ("BANK_OWNER_TOKEN", "PUBLISHER_OWNER_TOKEN", "BUYER_OWNER_TOKEN", "JWT_SECRET", "CORS_ORIGINS"):
        assert needle in text
    assert "HOSTING.md" in text


def test_warnings_do_not_block():
    env = hosted_env(FORWARDED_ALLOW_IPS="*", GATEWAY_PUBLIC_URL="http://localhost:8000/")
    warnings = hosting.hosted_config_warnings(env)
    assert any("FORWARDED_ALLOW_IPS" in w for w in warnings)
    assert any("GATEWAY_PUBLIC_URL" in w for w in warnings)
    hosting.enforce_hosted_config(env)  # still starts


def _import_gateway(extra_env: dict, tmp_path) -> subprocess.CompletedProcess:
    """Import gateway.main in a fresh interpreter: the guard runs at import, before any request is served."""
    env = {k: v for k, v in os.environ.items() if not k.endswith("_OWNER_TOKEN")}
    # Empty values win over a developer's .env (load_dotenv never overrides a variable that is already set).
    env.update({var: "" for var in hosting.OWNER_TOKEN_VARS})
    env.update({"DB_PATH": str(tmp_path / "hosted.db"), "SANCTIONS_ORACLE": "off", "BANK_CHAIN_READS": "off",
                "JWT_SECRET": STRONG, "CORS_ORIGINS": "https://doubloon.example.org", "EVENTS_INGEST_TOKEN": "",
                "PYTHONDONTWRITEBYTECODE": "1"})
    env.update(extra_env)
    return subprocess.run([sys.executable, "-c", "import gateway.main"], cwd=REPO_ROOT, env=env,
                          capture_output=True, text=True, timeout=120)


def test_gateway_refuses_to_start_hosted_without_owner_tokens(tmp_path):
    result = _import_gateway({"DOUBLOON_HOSTED": "1"}, tmp_path)
    assert result.returncode != 0
    assert "DOUBLOON_HOSTED=1 but this gateway is not safe to expose" in result.stderr
    assert "BANK_OWNER_TOKEN is empty" in result.stderr


def test_gateway_starts_hosted_with_every_token(tmp_path):
    result = _import_gateway({"DOUBLOON_HOSTED": "1", "BANK_OWNER_TOKEN": STRONG + "01",
                              "PUBLISHER_OWNER_TOKEN": STRONG + "02", "BUYER_OWNER_TOKEN": STRONG + "03"}, tmp_path)
    assert result.returncode == 0, result.stderr
