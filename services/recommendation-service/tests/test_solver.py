"""Verified synthetic fixtures only; never imported into business databases."""

import asyncio
import copy
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [
    str(ROOT / "services/recommendation-service"),
    str(ROOT / "libs/market-common"),
]
from recommendation_service import main
from recommendation_service.solver import PAIRS, BuildRequest, solve


@pytest.fixture
def dataset():
    attrs = {
        "CPU": {
            "socket": "AM5",
            "tdp_w": 65,
            "memory_type": "DDR5",
            "integrated_gpu": True,
        },
        "MOTHERBOARD": {
            "socket": "AM5",
            "memory_type": "DDR5",
            "form_factor": "ATX",
            "memory_slots": 4,
            "max_memory_gb": 128,
            "max_memory_speed_mhz": 6000,
            "m2_slots": 2,
            "sata_ports": 4,
            "installed_bios_revision": 3,
            "firmware_support": [
                {
                    "cpu_id": 1,
                    "source": "test manufacturer fixture",
                    "validation_status": "VERIFIED",
                    "minimum_revision": 2,
                }
            ],
            "pcie_x16_slots": 1,
            "gpu_interfaces": ["PCIe"],
            "system_overhead_w": 100,
            "cpu_power_connectors": {"8pin": 1},
        },
        "RAM": {
            "memory_type": "DDR5",
            "capacity_gb": 16,
            "modules": 2,
            "speed_mhz": 5600,
        },
        "SSD": {"capacity_gb": 1000, "interface": "NVMe"},
        "CASE": {
            "motherboard_forms": ["ATX"],
            "max_gpu_length_mm": 350,
            "max_cooler_height_mm": 170,
            "expansion_slots": 7,
            "psu_forms": ["ATX"],
        },
        "COOLER": {"sockets": ["AM5"], "height_mm": 150, "cooling_capacity_w": 180},
        "GPU": {
            "board_power_w": 200,
            "length_mm": 300,
            "slots_required": 3,
            "interface": "PCIe",
            "power_connectors": ["8pin", "8pin"],
        },
        "PSU": {
            "wattage_w": 750,
            "form_factor": "ATX",
            "gpu_connectors": {"8pin": 2},
            "cpu_connectors": {"8pin": 1},
        },
    }
    products = [
        {
            "productId": i,
            "name": c,
            "sku": c,
            "brand": "AMD" if c == "CPU" else "Test",
            "category": c,
            "priceCents": 10000,
            "currency": "EUR",
            "active": True,
            "validationStatus": "APPROVED",
            "publicationVersion": "v1",
            "attributes": a,
        }
        for i, (c, a) in enumerate(attrs.items(), 1)
    ]
    ids = {p["category"]: p["productId"] for p in products}
    edges = {
        tuple(sorted((ids[a], ids[b]))): {
            "rule": "test",
            "ruleVersion": "1",
            "provenance": "fixture",
            "validationStatus": "RULE_VALIDATED",
        }
        for a, b in PAIRS
    }
    return products, dict.fromkeys(ids.values(), 10), edges


def test_complete_exact_budget(dataset):
    result = solve(*dataset, BuildRequest(budget_cents=80000, explain=False))
    assert result["status"] == "ready"
    assert result["total_cents"] == 80000 and result["remaining_cents"] == 0
    assert len(result["items"]) == 8 and all(
        x["status"] == "PASS" for x in result["compatibility_checks"]
    )


@pytest.mark.parametrize(
    ("category", "key", "value"),
    [
        ("CPU", "socket", "LGA1700"),
        ("CPU", "tdp_w", -5),
        ("CPU", "tdp_w", True),
        ("MOTHERBOARD", "memory_slots", 1),
        ("MOTHERBOARD", "installed_bios_revision", 1),
        ("MOTHERBOARD", "firmware_support", []),
        ("MOTHERBOARD", "system_overhead_w", -50),
        ("MOTHERBOARD", "max_memory_gb", 8),
        ("MOTHERBOARD", "max_memory_speed_mhz", 4000),
        ("MOTHERBOARD", "gpu_interfaces", ["AGP"]),
        ("MOTHERBOARD", "pcie_x16_slots", 0),
        ("MOTHERBOARD", "m2_slots", 0),
        ("MOTHERBOARD", "cpu_power_connectors", {"8pin": 2}),
        ("RAM", "memory_type", "DDR4"),
        ("RAM", "modules", 5),
        ("RAM", "capacity_gb", 8),
        ("SSD", "interface", "unknown"),
        ("SSD", "capacity_gb", 100),
        ("CASE", "motherboard_forms", ["ITX"]),
        ("CASE", "max_gpu_length_mm", 100),
        ("CASE", "max_cooler_height_mm", 100),
        ("CASE", "expansion_slots", 1),
        ("CASE", "psu_forms", ["SFX"]),
        ("COOLER", "sockets", ["LGA1700"]),
        ("COOLER", "cooling_capacity_w", 20),
        ("PSU", "wattage_w", 300),
        ("PSU", "gpu_connectors", {"8pin": 1}),
        ("PSU", "cpu_connectors", {}),
        ("GPU", "power_connectors", ["8pin", "8pin", "8pin"]),
    ],
)
def test_incompatible_never_ready(dataset, category, key, value):
    products, stock, edges = dataset
    next(p for p in products if p["category"] == category)["attributes"][key] = value
    assert (
        solve(products, stock, edges, BuildRequest(budget_cents=200000))["status"]
        == "no_feasible_build"
    )


@pytest.mark.parametrize(
    "category,key",
    [
        ("MOTHERBOARD", "firmware_support"),
        ("RAM", "speed_mhz"),
        ("GPU", "slots_required"),
        ("PSU", "form_factor"),
        ("CASE", "psu_forms"),
    ],
)
def test_missing_critical_metadata(dataset, category, key):
    products, stock, edges = dataset
    del next(p for p in products if p["category"] == category)["attributes"][key]
    result = solve(products, stock, edges, BuildRequest(budget_cents=200000))
    assert result["status"] == "no_feasible_build"
    assert any("UNKNOWN" in x for x in result["reasons"])


def test_stock_budget_fees_and_quantities(dataset):
    request = BuildRequest(
        budget_cents=100000,
        fees_cents=1000,
        requirements={"ram_kits": 2, "storage_units": 2},
    )
    assert solve(*dataset, request)["status"] == "no_feasible_build"  # 101000 cents
    request.budget_cents = 101000
    result = solve(*dataset, request)
    assert result["status"] == "ready" and result["total_cents"] == 101000
    dataset[1][3] = 1
    assert solve(*dataset, request)["status"] == "no_feasible_build"


def test_graph_evidence_required(dataset):
    dataset[2].clear()
    assert (
        solve(*dataset, BuildRequest(budget_cents=200000))["status"]
        == "no_feasible_build"
    )


def test_integrated_graphics(dataset):
    req = BuildRequest(budget_cents=70000, requirements={"gpu_required": False})
    assert solve(*dataset, req)["status"] == "ready"
    dataset[0][0]["attributes"]["integrated_gpu"] = False
    assert solve(*dataset, req)["status"] == "no_feasible_build"


def test_search_is_bounded(dataset):
    assert (
        solve(*dataset, BuildRequest(budget_cents=200000), max_nodes=1)["status"]
        == "search_limit_reached"
    )


def test_not_mutating_inputs(dataset):
    before = copy.deepcopy(dataset)
    solve(*dataset, BuildRequest(budget_cents=200000))
    assert dataset == before


@pytest.mark.parametrize(
    "change",
    [
        {"budget_cents": True},
        {"budget_cents": -1},
        {"budget_cents": 1.5},
        {"sql": "DROP TABLE"},
    ],
)
def test_rejects_bad_requests(change):
    with pytest.raises(ValidationError):
        BuildRequest.model_validate({"budget_cents": 100000, **change})


def test_authentication_required():
    with TestClient(main.app) as client:
        assert (
            client.post("/api/ai/builds", json={"budget_cents": 100000}).status_code
            == 401
        )
        assert client.post("/api/ai/chat", json={"message": "hello"}).status_code == 401


@pytest.mark.parametrize(
    "mutation", ["price", "stock", "inactive", "attributes", "graph"]
)
def test_live_snapshot_revalidation(dataset, monkeypatch, mutation):
    second = copy.deepcopy(dataset)
    if mutation == "price":
        second[0][0]["priceCents"] += 1
    if mutation == "stock":
        second[1][1] = 0
    if mutation == "inactive":
        second[0][0]["active"] = False
    if mutation == "attributes":
        second[0][0]["attributes"]["tdp_w"] = 70
    if mutation == "graph":
        second[2].clear()
    calls = iter([dataset, second])

    async def snapshot(*args):
        return next(calls)

    monkeypatch.setattr(main, "build_snapshot", snapshot)
    main.app.dependency_overrides[main.user] = lambda: "test-token"
    try:
        with TestClient(main.app) as client:
            result = client.post(
                "/api/ai/builds", json={"budget_cents": 100000, "explain": False}
            )
            assert (
                result.status_code == 200
                and result.json()["status"] == "requote_required"
            )
            assert result.json()["items"] == []
    finally:
        main.app.dependency_overrides.clear()


def test_paid_model_blocked(monkeypatch):
    monkeypatch.setattr(
        main,
        "config",
        lambda: {"OPENROUTER_API_KEY": "test-only", "OPENROUTER_MODEL": "paid-model"},
    )

    def handler(request):
        raise AssertionError("Paid configuration must never call provider")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await main.explain(client, [])
            assert not result["available"]

    asyncio.run(run())


def test_provider_failure_does_not_change_solver(dataset, monkeypatch):
    async def snapshot(*args):
        return dataset

    async def explanation(*args):
        return {"available": False, "reason": "FREE_PROVIDER_UNAVAILABLE"}

    monkeypatch.setattr(main, "build_snapshot", snapshot)
    monkeypatch.setattr(main, "explain", explanation)
    main.app.dependency_overrides[main.user] = lambda: "test-token"
    try:
        with TestClient(main.app) as client:
            result = client.post("/api/ai/builds", json={"budget_cents": 100000}).json()
            assert (
                result["status"] == "ready" and not result["explanation"]["available"]
            )
    finally:
        main.app.dependency_overrides.clear()


def test_unvalidated_graph_proof_rejected(dataset):
    for proof in dataset[2].values():
        proof["validationStatus"] = "PENDING"
    assert (
        solve(*dataset, BuildRequest(budget_cents=100000))["status"]
        == "no_feasible_build"
    )


def test_chat_drafts_constraints_without_running_solver(monkeypatch):
    async def answer(*args):
        return "free-test:free", '{"budget_cents":120000}'

    monkeypatch.setattr(main, "completion", answer)
    main.app.dependency_overrides[main.user] = lambda: "test-token"
    try:
        with TestClient(main.app) as client:
            result = client.post("/api/ai/chat", json={"message": "PC 1200 EUR"}).json()
            assert (
                result["status"] == "confirmation_required"
                and result["build_created"] is False
            )
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "reply",
    [
        "{}",
        "not JSON",
        '{"budget_cents":-1}',
        '{"budget_cents":100000,"sql":"anything"}',
    ],
)
def test_invalid_model_output_never_executes_build(monkeypatch, reply):
    async def answer(*args):
        return "free-test:free", reply

    monkeypatch.setattr(main, "completion", answer)
    main.app.dependency_overrides[main.user] = lambda: "test-token"
    try:
        with TestClient(main.app) as client:
            assert (
                client.post("/api/ai/chat", json={"message": "PC"}).status_code == 503
            )
    finally:
        main.app.dependency_overrides.clear()


def test_free_only_request_and_no_secret_in_prompt(monkeypatch):
    monkeypatch.setattr(
        main,
        "config",
        lambda: {"OPENROUTER_API_KEY": "test-secret", "OPENROUTER_MODEL": "test:free"},
    )

    def handle(request):
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "test:free",
                            "pricing": {"prompt": "0", "completion": "0"},
                        }
                    ]
                },
            )
        import json

        body = json.loads(request.content)
        assert body["provider"]["max_price"] == {
            "prompt": 0,
            "completion": 0,
            "request": 0,
        }
        assert body["provider"]["allow_fallbacks"] is False
        assert "test-secret" not in str(body)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Explanation"}}]}
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            assert (await main.explain(client, []))["available"]

    asyncio.run(run())


def test_null_sockets_do_not_count_as_matching(dataset):
    dataset[0][0]["attributes"]["socket"] = None
    dataset[0][1]["attributes"]["socket"] = None
    assert (
        solve(*dataset, BuildRequest(budget_cents=100000))["status"]
        == "no_feasible_build"
    )
