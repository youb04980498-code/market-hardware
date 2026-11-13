"""Read-only live verification. Never print credentials or authentication responses."""

import argparse
from pathlib import Path

import httpx
from dotenv import dotenv_values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--platform-env",
        type=Path,
        default=Path(__file__).resolve().parents[1] / ".env",
    )
    parser.add_argument("--api", default="http://127.0.0.1:8091")
    parser.add_argument("--gateway", default="http://127.0.0.1:8080")
    parser.add_argument("--with-llm", action="store_true")
    args = parser.parse_args()
    config = dotenv_values(args.platform_env)
    if not config.get("DEV_CUSTOMER_EMAIL") or not config.get("DEV_CUSTOMER_PASSWORD"):
        raise SystemExit(
            "Missing local development identity; use --platform-env with your existing ignored .env."
        )
    with httpx.Client(timeout=95, trust_env=False) as client:
        health = client.get(args.api + "/health")
        health.raise_for_status()
        anonymous = client.post(
            args.api + "/api/ai/builds", json={"budget_cents": 120000}
        )
        assert anonymous.status_code == 401, "Unauthenticated access must be rejected"
        login = client.post(
            args.gateway + "/api/auth/login",
            json={
                "username": config["DEV_CUSTOMER_EMAIL"],
                "password": config["DEV_CUSTOMER_PASSWORD"],
            },
        )
        if login.status_code != 200:
            raise SystemExit(
                "Existing gateway login unavailable (HTTP "
                + str(login.status_code)
                + "); no authenticated result verified."
            )
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        result = client.post(
            args.api + "/api/ai/builds",
            json={"budget_cents": 120000, "explain": False},
            headers=headers,
        )
        result.raise_for_status()
        build = result.json()
        assert build["status"] in (
            "ready",
            "no_feasible_build",
            "search_limit_reached",
            "requote_required",
        )
        assert build["reservations_created"] is False
        if build["status"] == "ready":
            assert build["total_cents"] <= 120000
            assert all(row["status"] == "PASS" for row in build["compatibility_checks"])
            assert build["items"]
        else:
            assert not build["items"]
        print(
            "PASS: process health, authentication and real upstream reads; solver status:",
            build["status"],
        )
        for reason in build.get("reasons", []):
            print("  ", reason)
        if args.with_llm:
            chat = client.post(
                args.api + "/api/ai/chat",
                json={
                    "message": "Gaming PC, budget 1200 EUR, 32 GB RAM, 1000 GB storage."
                },
                headers=headers,
            )
            if chat.status_code == 200:
                assert chat.json()["status"] == "confirmation_required"
                assert chat.json()["build_created"] is False
                print("PASS: free-model interpretation produced a draft, not a build.")
            else:
                print(
                    "UNVERIFIED: free-model interpretation unavailable, HTTP",
                    chat.status_code,
                )


if __name__ == "__main__":
    main()
