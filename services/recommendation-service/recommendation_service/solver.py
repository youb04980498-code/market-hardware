"""Deterministic bounded branch-and-bound; unknown critical specifications fail closed."""

from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Requirements(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_ram_gb: int = Field(default=16, strict=True, ge=1, le=1024)
    min_storage_gb: int = Field(default=500, strict=True, ge=1, le=100_000)
    ram_kits: int = Field(default=1, strict=True, ge=1, le=4)
    storage_units: int = Field(default=1, strict=True, ge=1, le=8)
    gpu_required: bool = True


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cpu_brand: Literal["AMD", "Intel"] | None = None


class BuildRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_cents: int = Field(strict=True, ge=1, le=100_000_000)
    usage: Literal["gaming", "creation", "office"] = "gaming"
    requirements: Requirements = Field(default_factory=Requirements)
    preferences: Preferences = Field(default_factory=Preferences)
    fees_cents: int = Field(default=0, strict=True, ge=0, le=1_000_000)
    explain: bool = True


PAIRS = [
    ("CPU", "MOTHERBOARD"),
    ("CPU", "COOLER"),
    ("MOTHERBOARD", "RAM"),
    ("MOTHERBOARD", "CASE"),
    ("MOTHERBOARD", "SSD"),
    ("GPU", "CASE"),
    ("GPU", "PSU"),
    ("COOLER", "CASE"),
]
ORDER = ["CPU", "MOTHERBOARD", "RAM", "SSD", "CASE", "COOLER", "GPU", "PSU"]


def quantity(category, request):
    return {
        "RAM": request.requirements.ram_kits,
        "SSD": request.requirements.storage_units,
    }.get(category, 1)


def validate(parts, request, edges):
    """May also validate partial assignments to prune the search before expanding them."""
    checks = []

    def record(rule, passed, evidence):
        checks.append(
            {"rule": rule, "status": "PASS" if passed else "FAIL", "evidence": evidence}
        )

    def check(rule, fn):
        try:
            passed = bool(fn())
            record(rule, passed, "approved published technical attributes")
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            checks.append(
                {
                    "rule": rule,
                    "status": "UNKNOWN",
                    "evidence": "critical specification missing",
                }
            )

    a = {k: v.get("attributes") or {} for k, v in parts.items()}
    positive_fields = {
        "CPU": ["tdp_w"],
        "MOTHERBOARD": [
            "memory_slots",
            "max_memory_gb",
            "max_memory_speed_mhz",
            "system_overhead_w",
        ],
        "RAM": ["capacity_gb", "modules", "speed_mhz"],
        "SSD": ["capacity_gb"],
        "GPU": ["board_power_w", "length_mm", "slots_required"],
        "PSU": ["wattage_w"],
        "CASE": ["max_gpu_length_mm", "max_cooler_height_mm", "expansion_slots"],
        "COOLER": ["height_mm", "cooling_capacity_w"],
    }
    text_fields = {
        "CPU": ["socket", "memory_type"],
        "MOTHERBOARD": ["socket", "memory_type", "form_factor"],
        "RAM": ["memory_type"],
        "SSD": ["interface"],
        "GPU": ["interface"],
        "PSU": ["form_factor"],
    }
    list_fields = {
        "CASE": ["motherboard_forms", "psu_forms"],
        "COOLER": ["sockets"],
        "MOTHERBOARD": ["gpu_interfaces"] if request.requirements.gpu_required else [],
    }
    for category, attrs in a.items():
        check(
            category + "_text_specifications",
            lambda attrs=attrs, category=category: all(
                isinstance(attrs[k], str) and bool(attrs[k].strip())
                for k in text_fields.get(category, [])
            ),
        )
        check(
            category + "_list_specifications",
            lambda attrs=attrs, category=category: all(
                isinstance(attrs[k], list)
                and bool(attrs[k])
                and all(isinstance(v, str) and bool(v.strip()) for v in attrs[k])
                for k in list_fields.get(category, [])
            ),
        )
        check(
            category + "_positive_specifications",
            lambda attrs=attrs, category=category: all(
                type(attrs[k]) is int and attrs[k] > 0
                for k in positive_fields.get(category, [])
            ),
        )

    def connectors(mapping):
        return (
            isinstance(mapping, dict)
            and bool(mapping)
            and all(
                isinstance(k, str) and type(v) is int and v >= 0
                for k, v in mapping.items()
            )
        )

    if "PSU" in a:
        check(
            "psu_connector_specifications",
            lambda: (
                connectors(a["PSU"]["cpu_connectors"])
                and connectors(a["PSU"]["gpu_connectors"])
            ),
        )
    if "MOTHERBOARD" in a:
        check(
            "board_connector_specifications",
            lambda: connectors(a["MOTHERBOARD"]["cpu_power_connectors"]),
        )
    for left, right in PAIRS:
        if left in parts and right in parts:
            key = tuple(
                sorted((int(parts[left]["productId"]), int(parts[right]["productId"])))
            )
            proof = edges.get(key)
            record(
                left + "_" + right + "_graph",
                bool(proof)
                and proof.get("validationStatus") == "RULE_VALIDATED"
                and bool(proof.get("ruleVersion"))
                and bool(proof.get("provenance")),
                proof or "No validated graph evidence",
            )
    if "CPU" in a and "MOTHERBOARD" in a:
        check("cpu_socket", lambda: a["CPU"]["socket"] == a["MOTHERBOARD"]["socket"])
        check(
            "cpu_memory_generation",
            lambda: a["CPU"]["memory_type"] == a["MOTHERBOARD"]["memory_type"],
        )

        def firmware():
            support = a["MOTHERBOARD"]["firmware_support"]
            return any(
                row["cpu_id"] == int(parts["CPU"]["productId"])
                and row["source"]
                and row["validation_status"] in ("VERIFIED", "RULE_VALIDATED")
                and type(row["minimum_revision"]) is int
                and type(a["MOTHERBOARD"]["installed_bios_revision"]) is int
                and a["MOTHERBOARD"]["installed_bios_revision"]
                >= row["minimum_revision"]
                for row in support
            )

        check("verified_bios_revision", firmware)
    if "RAM" in a:
        check(
            "ram_capacity",
            lambda: (
                a["RAM"]["capacity_gb"] * request.requirements.ram_kits
                >= request.requirements.min_ram_gb
            ),
        )
    if "RAM" in a and "MOTHERBOARD" in a:
        check(
            "memory_generation",
            lambda: a["RAM"]["memory_type"] == a["MOTHERBOARD"]["memory_type"],
        )
        check(
            "memory_slots",
            lambda: (
                a["RAM"]["modules"] * request.requirements.ram_kits
                <= a["MOTHERBOARD"]["memory_slots"]
            ),
        )
        check(
            "max_memory",
            lambda: (
                a["RAM"]["capacity_gb"] * request.requirements.ram_kits
                <= a["MOTHERBOARD"]["max_memory_gb"]
            ),
        )
        check(
            "memory_frequency",
            lambda: (
                0 < a["RAM"]["speed_mhz"] <= a["MOTHERBOARD"]["max_memory_speed_mhz"]
            ),
        )
    if "SSD" in a:
        check(
            "storage_capacity",
            lambda: (
                a["SSD"]["capacity_gb"] * request.requirements.storage_units
                >= request.requirements.min_storage_gb
            ),
        )
    if "SSD" in a and "MOTHERBOARD" in a:

        def storage():
            if a["SSD"]["interface"] == "NVMe":
                return (
                    request.requirements.storage_units <= a["MOTHERBOARD"]["m2_slots"]
                )
            return (
                a["SSD"]["interface"] == "SATA"
                and request.requirements.storage_units <= a["MOTHERBOARD"]["sata_ports"]
            )

        check("storage_interfaces_and_slots", storage)
    if "CASE" in a and "MOTHERBOARD" in a:
        check(
            "board_form_factor",
            lambda: a["MOTHERBOARD"]["form_factor"] in a["CASE"]["motherboard_forms"],
        )
    if "COOLER" in a and "CPU" in a:
        check("cooler_mount", lambda: a["CPU"]["socket"] in a["COOLER"]["sockets"])
        check(
            "cooling_capacity",
            lambda: a["COOLER"]["cooling_capacity_w"] >= a["CPU"]["tdp_w"],
        )
    if "CASE" in a and "COOLER" in a:
        check(
            "cooler_clearance",
            lambda: 0 < a["COOLER"]["height_mm"] <= a["CASE"]["max_cooler_height_mm"],
        )
    if "GPU" in a and "CASE" in a:
        check(
            "gpu_length",
            lambda: 0 < a["GPU"]["length_mm"] <= a["CASE"]["max_gpu_length_mm"],
        )
        check(
            "gpu_expansion_slots",
            lambda: 0 < a["GPU"]["slots_required"] <= a["CASE"]["expansion_slots"],
        )
    if "GPU" in a and "MOTHERBOARD" in a:
        check(
            "gpu_interface_and_board_slots",
            lambda: (
                a["GPU"]["interface"] in a["MOTHERBOARD"]["gpu_interfaces"]
                and a["MOTHERBOARD"]["pcie_x16_slots"] >= 1
            ),
        )
    if "PSU" in a and "CASE" in a:
        check(
            "psu_form_factor", lambda: a["PSU"]["form_factor"] in a["CASE"]["psu_forms"]
        )
    if "PSU" in a and "GPU" in a:
        check(
            "gpu_power_connectors",
            lambda: all(
                a["PSU"]["gpu_connectors"][k] >= v
                for k, v in Counter(a["GPU"]["power_connectors"]).items()
            ),
        )
    if (
        "CPU" in a
        and "MOTHERBOARD" in a
        and "PSU" in a
        and ("GPU" in a or not request.requirements.gpu_required)
    ):
        # Additional system consumption must be a published specification, not an invented constant.
        check(
            "psu_headroom_25_percent",
            lambda: (
                a["PSU"]["wattage_w"] * 4
                >= 5
                * (
                    a["CPU"]["tdp_w"]
                    + a.get("GPU", {}).get("board_power_w", 0)
                    + a["MOTHERBOARD"]["system_overhead_w"]
                )
            ),
        )
        check(
            "cpu_power_connectors",
            lambda: all(
                a["PSU"]["cpu_connectors"][k] >= v
                for k, v in a["MOTHERBOARD"]["cpu_power_connectors"].items()
            ),
        )
    if not request.requirements.gpu_required and "CPU" in a:
        check("integrated_graphics", lambda: a["CPU"]["integrated_gpu"] is True)
    return checks


def solve(products, stocks, edges, request, max_nodes=100_000):
    categories = [c for c in ORDER if c != "GPU" or request.requirements.gpu_required]
    pools = {
        c: sorted(
            [
                p
                for p in products
                if p["category"] == c
                and p["active"]
                and p["validationStatus"] == "APPROVED"
                and p["currency"] == "EUR"
                and type(p["priceCents"]) is int
                and p["priceCents"] > 0
                and stocks.get(int(p["productId"]), 0) >= quantity(c, request)
                and (
                    c != "CPU"
                    or not request.preferences.cpu_brand
                    or p["brand"] == request.preferences.cpu_brand
                )
            ],
            key=lambda p: (p["priceCents"], int(p["productId"])),
        )
        for c in categories
    }
    missing = [c for c in categories if not pools[c]]
    if missing:
        return {
            "status": "no_feasible_build",
            "reasons": ["NO_AVAILABLE_" + c for c in missing],
            "items": [],
        }
    best, best_total, visited, limited = None, request.budget_cents + 1, 0, False
    failures = set()

    def visit(parts, cost, index):
        nonlocal best, best_total, visited, limited
        visited += 1
        if visited > max_nodes:
            limited = True
            return
        if cost > request.budget_cents or cost >= best_total:
            return
        checks = validate(parts, request, edges)
        bad = [x for x in checks if x["status"] != "PASS"]
        if bad:
            failures.update(x["status"] + ":" + x["rule"] for x in bad)
            return
        if index == len(categories):
            best, best_total = dict(parts), cost
            return
        lower = sum(
            pools[c][0]["priceCents"] * quantity(c, request) for c in categories[index:]
        )
        if cost + lower > request.budget_cents or cost + lower >= best_total:
            failures.add("BUDGET_EXCEEDED")
            return
        category = categories[index]
        for p in pools[category]:
            if limited:
                break
            visit(
                {**parts, category: p},
                cost + p["priceCents"] * quantity(category, request),
                index + 1,
            )

    visit({}, request.fees_cents, 0)
    if best is None:
        return {
            "status": "search_limit_reached" if limited else "no_feasible_build",
            "items": [],
            "reasons": sorted(failures),
            "searched_nodes": visited,
            "alternatives": [],
            "next_steps": [
                "Enrich missing critical attributes in UnoPim and republish approved products; do not infer unknown compatibility.",
                "For budget failures, increase the budget or explicitly reduce requirements.",
            ],
        }
    return {
        "status": "ready",
        "items": [
            {
                **p,
                "product_id": int(p["productId"]),
                "unit_price_cents": p["priceCents"],
                "quantity": quantity(c, request),
                "justification": "Lowest-cost candidate satisfying the declared constraints and recorded checks.",
            }
            for c, p in best.items()
        ],
        "total_cents": best_total,
        "remaining_cents": request.budget_cents - best_total,
        "fees_cents": request.fees_cents,
        "compatibility_checks": validate(best, request, edges),
        "searched_nodes": visited,
        "optimality_proven": not limited,
        "objective": "lowest_cost_satisfying_declared_requirements",
        "warnings": [
            "No FPS or benchmark promise; OS and peripherals are excluded unless represented by explicit fees."
        ],
    }
