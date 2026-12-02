"""Score educational fit and explain the hard admission filters."""

from collections import Counter


def failure_reasons(slot: dict, group: dict) -> list[str]:
    reasons = []
    if not slot["open"]:
        reasons.append("closed")
    if slot["starts"] < group["arrival_minute"] or slot["ends"] > group["departure_minute"]:
        reasons.append("outside_visit")
    if slot["age_min"] > group["youngest"] or slot["age_max"] < group["oldest"]:
        reasons.append("age_band")
    if group["step_free"] and not slot["step_free"]:
        reasons.append("step_access")
    if group["party_size"] > slot["remaining"]:
        reasons.append("capacity")
    return reasons


def relevance(slot: dict, group: dict) -> float:
    tags = set(group["interest_tags"])
    coverage = len(tags.intersection(slot["interest_tags"])) / len(tags)
    age_distance = abs((slot["age_min"] + slot["age_max"]) - (group["youngest"] + group["oldest"])) / 2
    return round(8 * coverage + 0.6 / (1 + age_distance), 3)


def prepare(slots: list[dict], group: dict) -> tuple[list[dict], dict]:
    eligible = []
    rejected = Counter()
    for slot in slots:
        failures = failure_reasons(slot, group)
        if failures:
            rejected.update(failures)
        else:
            eligible.append({**slot, "relevance": relevance(slot, group)})
    return eligible, dict(rejected)
