"""Rerank feasible timetables using theme variety and transition costs."""

from itertools import combinations

from domain.relevance import prepare

_FLOOR_TRAVEL = {
    frozenset(("pond", "lab")): 12,
    frozenset(("pond", "grove")): 10,
    frozenset(("pond", "ridge")): 17,
    frozenset(("lab", "grove")): 8,
    frozenset(("lab", "ridge")): 16,
    frozenset(("grove", "ridge")): 9,
}
_MAX_ELIGIBLE_SLOTS = 100


def transition_minutes(left: dict, right: dict) -> int:
    if left["venue"] == right["venue"]:
        return 5
    return _FLOOR_TRAVEL[frozenset((left["venue"], right["venue"]))]


def itinerary_cost(path: tuple[dict, ...]) -> int | None:
    if len({slot["lesson_code"] for slot in path}) != len(path):
        return None
    idle = 0
    for left, right in zip(path, path[1:]):
        remaining = right["starts"] - left["ends"] - transition_minutes(left, right)
        if remaining < 0:
            return None
        idle += remaining
    return idle


def plan_slots(slots: list[dict], group: dict) -> tuple[list[dict], dict]:
    eligible, rejected = prepare(slots, group)
    eligible.sort(key=lambda item: (item["starts"], item["code"]))
    ranked = sorted(eligible, key=lambda item: (-item["relevance"], item["starts"], item["code"]))
    summary = {
        "relevance_order": [{"code": x["code"], "score": x["relevance"]} for x in ranked[:12]],
        "eligible_count": len(eligible),
        "filter_counts": rejected,
        "themes": [],
        "score": None,
    }
    if len(eligible) > _MAX_ELIGIBLE_SLOTS:
        return [], {**summary, "search_limit": _MAX_ELIGIBLE_SLOTS,
                    "instruction": "请先缩小访问时段"}
    for length in range(min(group["lesson_count"], len(eligible)), 0, -1):
        best, best_key = (), None
        for path in combinations(eligible, length):
            idle = itinerary_cost(path)
            if idle is None:
                continue
            themes = sorted({slot["theme"] for slot in path})
            score = round(sum(slot["relevance"] for slot in path) + 5 * len(themes) - .035 * idle, 3)
            order = (-score, tuple(slot["starts"] for slot in path), tuple(slot["code"] for slot in path))
            if best_key is None or order < best_key:
                best, best_key = path, order
                summary.update(score=score, themes=themes, idle_after_travel=idle)
        if best:
            return list(best), summary
    return [], summary
