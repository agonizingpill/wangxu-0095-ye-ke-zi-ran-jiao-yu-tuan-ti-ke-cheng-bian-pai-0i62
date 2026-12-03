"""End-to-end verification of the mid-tour continuation workflow over HTTP.

Prerequisite: ``python -m scripts.seed_replan_world --reset`` and the API on
$API_BASE (default http://127.0.0.1:19394).  The script drives the real
endpoints, fires the two groups' continue calls simultaneously, and checks the
swap ledger, seat accounting, retry idempotency, shortfall preservation and
role permissions.  Exits non-zero if any assertion fails.
"""

import json
import os
import sys
import threading
import urllib.error
import urllib.request

BASE = os.environ.get("API_BASE", "http://127.0.0.1:19394").rstrip("/")
DAY = "2026-12-06"
ADMIN_PASSWORD = os.environ.get("DEMO_ADMIN_PASSWORD", "admin-wangxu-demo")
VIEWER_PASSWORD = os.environ.get("DEMO_VIEWER_PASSWORD", "viewer-wangxu-demo")

failures: list[str] = []
passes = 0


def check(label: str, condition: bool, detail=""):
    global passes
    if condition:
        passes += 1
        print(f"  PASS  {label}")
    else:
        failures.append(f"{label} {detail}")
        print(f"  FAIL  {label} {detail}")


def request(method: str, path: str, token: str | None = None, body=None):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}


def login(username: str, password: str) -> str:
    status, body = request("POST", "/auth/login", body={"username": username, "password": password})
    check(f"login {username}", status == 200 and bool(body.get("access_token")), f"status={status} body={body}")
    return body.get("access_token", "")


def booked_plan_ids(token: str) -> dict[str, int]:
    status, body = request("GET", "/plans?state=booked", token)
    check("list booked plans", status == 200, f"status={status}")
    return {row["cohort_code"]: row["id"] for row in body.get("plans", [])}


def continue_call(token: str, plan_id: int, payload: dict, barrier: threading.Barrier | None = None):
    if barrier is not None:
        barrier.wait()
    return request("POST", f"/plans/{plan_id}/continue", token, payload)


def main():
    print(f"== 野课续排端到端核对  API={BASE}  day={DAY} ==")
    admin = login("admin", ADMIN_PASSWORD)
    viewer = login("viewer", VIEWER_PASSWORD)

    plans = booked_plan_ids(admin)
    check("scenario plans present",
          {"HEMIAO-6", "NINGPU-08", "WETLAND-3"} <= set(plans), f"plans={plans}")
    p1, p2, p3 = plans["HEMIAO-6"], plans["NINGPU-08"], plans["WETLAND-3"]

    status, susp = request("GET", f"/slot-suspensions?day={DAY}", admin)
    check("报停记录三条", status == 200 and len(susp.get("suspensions", [])) == 3,
          f"body={susp}")

    # --- 两团同时提交：禾苗 P1 与宁浦 P2 在屏障后并发续排 -----------------
    print("\n[1] 两团同时提交续排（屏障并发）")
    barrier = threading.Barrier(2)
    outcomes: dict[str, tuple[int, dict]] = {}

    def worker(name, plan_id, key, note):
        try:
            outcomes[name] = continue_call(
                admin, plan_id, {"idempotency_key": key, "note": note}, barrier,
            )
        except Exception as exc:  # noqa: BLE001
            outcomes[name] = (0, {"exception": repr(exc)})

    t1 = threading.Thread(target=worker, args=("hemiao", p1, "demo-hemiao-continue-001",
                                               "禾苗中途续排：种子拓印报停"))
    t2 = threading.Thread(target=worker, args=("ningpu", p2, "demo-ningpu-continue-001",
                                               "宁浦中途续排：树皮触迹报停"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    s1, b1 = outcomes.get("hemiao", (0, {}))
    s2, b2 = outcomes.get("ningpu", (0, {}))
    c1, c2 = b1.get("continuation", {}), b2.get("continuation", {})
    print(f"  禾苗 HTTP {s1} status={c1.get('status')} -> {c1.get('result_codes')}")
    print(f"  宁浦 HTTP {s2} status={c2.get('status')} -> {c2.get('result_codes')}")

    check("禾苗续排 200 applied", s1 == 200 and c1.get("status") == "applied", f"{s1} {b1}")
    check("宁浦续排 200 applied", s2 == 200 and c2.get("status") == "applied", f"{s2} {b2}")

    check("禾苗：保留 LENS-0900", c1.get("kept_codes") == ["LENS-0900"], str(c1.get("kept_codes")))
    check("禾苗：换下 SEED-0950", c1.get("removed_codes") == ["SEED-0950"], str(c1.get("removed_codes")))
    check("禾苗：补上 MESH-0940", c1.get("added_codes") == ["MESH-0940"], str(c1.get("added_codes")))
    check("禾苗：转场原点=max(报停560,散场575)=575",
          c1.get("origin_minute") == 575 and c1.get("report_minute") == 560
          and c1.get("dispersal_minute") == 575, str({k: c1.get(k) for k in ("report_minute", "dispersal_minute", "origin_minute")}))
    check("禾苗：全单原编排分 21.54", float(c1.get("score") or 0) == 21.54, str(c1.get("score")))

    check("宁浦：保留 RIDGE-0800", c2.get("kept_codes") == ["RIDGE-0800"], str(c2.get("kept_codes")))
    check("宁浦：换下 BARK-1015", c2.get("removed_codes") == ["BARK-1015"], str(c2.get("removed_codes")))
    check("宁浦：补上 MESH-0940", c2.get("added_codes") == ["MESH-0940"], str(c2.get("added_codes")))
    check("宁浦：转场原点=max(报停560,散场520)=560（山脊→池岸17分钟）",
          c2.get("origin_minute") == 560 and c2.get("anchor_slot_code") == "RIDGE-0800",
          str({k: c2.get(k) for k in ("anchor_slot_code", "report_minute", "dispersal_minute", "origin_minute")}))
    check("宁浦：全单原编排分 14.495", float(c2.get("score") or 0) == 14.495, str(c2.get("score")))

    # --- 余位核对：两团同换 MESH，16+8=24 恰好占满，且其余座位只退换下的座 ----
    print("\n[2] 现有余位与座位退换核对")
    status, slots_body = request("GET", f"/slots?day={DAY}", admin)
    slots = {row["code"]: row for row in slots_body.get("slots", [])}
    expected_remaining = {
        "MESH-0940": 0,    # 24 - 16(禾苗) - 8(宁浦)
        "LENS-0900": 10,   # 26 - 16（禾苗保留原座）
        "SEED-0950": 26,   # 26 - 16（禾苗换下，座位退回）
        "RIDGE-0800": 16,  # 24 - 8（宁浦保留原座）
        "BARK-1015": 23,   # 23 - 8（宁浦换下，座位退回）
        "MARSH-0900": 8,   # 20 - 12（湿地三团未动）
        "MOSS-1030": 8,    # 20 - 12（湿地三团未动）
    }
    for code, expected in expected_remaining.items():
        got = slots.get(code, {}).get("remaining")
        check(f"余位 {code} = {expected}", got == expected, f"got={got} capacity={slots.get(code, {}).get('capacity')}")
    check("无超售（余位非负）", all(row["remaining"] >= 0 for row in slots.values()))

    # --- 查课单接口核对换下/补上 -------------------------------------------
    print("\n[3] GET /plans/{id} 核对当前课单与换课台账")
    s1, view1 = request("GET", f"/plans/{p1}", admin)
    codes1 = [row["code"] for row in view1.get("itinerary", [])]
    check("禾苗课单当前班次 [LENS-0900, MESH-0940]", codes1 == ["LENS-0900", "MESH-0940"], str(codes1))
    origins1 = {row["code"]: row.get("origin") for row in view1.get("itinerary", [])}
    check("禾苗班次来源标记 original/added",
          origins1.get("LENS-0900") == "original" and origins1.get("MESH-0940") == "added", str(origins1))
    mesh_row = next((r for r in view1["itinerary"] if r["code"] == "MESH-0940"), {})
    check("补上的 MESH 已占 16 座且未释放", mesh_row.get("reserved") == 16 and mesh_row.get("released_at") is None,
          str(mesh_row))
    lens_row = next((r for r in view1["itinerary"] if r["code"] == "LENS-0900"), {})
    check("保留的 LENS 沿用原 16 座", lens_row.get("reserved") == 16 and lens_row.get("released_at") is None,
          str(lens_row))
    conts1 = view1.get("continuations", [])
    check("禾苗换课台账仅 1 条 applied", len(conts1) == 1 and conts1[0]["status"] == "applied",
          f"count={len(conts1)}")

    s2, view2 = request("GET", f"/plans/{p2}", admin)
    codes2 = [row["code"] for row in view2.get("itinerary", [])]
    check("宁浦课单当前班次 [RIDGE-0800, MESH-0940]", codes2 == ["RIDGE-0800", "MESH-0940"], str(codes2))
    conts2 = view2.get("continuations", [])
    check("宁浦换课台账仅 1 条 applied", len(conts2) == 1 and conts2[0]["status"] == "applied",
          f"count={len(conts2)}")

    # --- 重试不重复换座：同键重放 + 无键裸重试 ------------------------------
    print("\n[4] 重试幂等")
    s, replay_key = continue_call(admin, p1, {"idempotency_key": "demo-hemiao-continue-001"})
    rc = replay_key.get("continuation", {})
    check("同幂等键重试返回 replayed", s == 200 and rc.get("replayed") is True
          and rc.get("id") == c1.get("id"), f"status={s} body={replay_key}")
    s, replay_bare = request("POST", f"/plans/{p2}/continue", admin, {})
    rc2 = replay_bare.get("continuation", {})
    check("无键裸重试命中既有续排 replayed", s == 200 and rc2.get("replayed") is True
          and rc2.get("id") == c2.get("id"), f"status={s} body={replay_bare}")
    s, cont_list = request("GET", f"/plans/{p1}/continuations", admin)
    check("重试后台账仍只有 1 条（未重复换座）",
          s == 200 and len(cont_list.get("continuations", [])) == 1, str(cont_list)[:300])
    s, slots_after_retry = request("GET", f"/slots?day={DAY}", admin)
    mesh_after = next(r for r in slots_after_retry["slots"] if r["code"] == "MESH-0940")
    check("重试后 MESH 余位仍为 0（未重复占位）", mesh_after["remaining"] == 0, str(mesh_after))

    # --- 排不齐原定节数：WETLAND-3 保留原单原座 ---------------------------
    print("\n[5] 排不齐 -> 原单原座（湿地研学三团，报停晚于散场）")
    s3, b3 = request("POST", f"/plans/{p3}/continue", admin,
                     {"idempotency_key": "demo-wetland-shortfall-001", "note": "晚报告停致转场不可行"})
    c3 = b3.get("continuation", {})
    print(f"  湿地 HTTP {s3} status={c3.get('status')} message={c3.get('message')}")
    check("湿地续排返回 200 shortfall", s3 == 200 and c3.get("status") == "shortfall", f"{s3} {b3}")
    check("shortfall 不产生换下/补上",
          c3.get("removed_codes") == [] and c3.get("added_codes") == []
          and c3.get("kept_codes") == [], str(c3))
    check("shortfall 记录转场原点=max(报停600,散场580)=600", c3.get("origin_minute") == 600,
          str({k: c3.get(k) for k in ("report_minute", "dispersal_minute", "origin_minute")}))
    s, view3 = request("GET", f"/plans/{p3}", admin)
    codes3 = [row["code"] for row in view3.get("itinerary", [])]
    check("湿地课单仍是原班次 [MARSH-0900, MOSS-1030]",
          codes3 == ["MARSH-0900", "MOSS-1030"], str(codes3))
    seats_ok = all(r.get("reserved") == 12 and r.get("released_at") is None
                   for r in view3.get("itinerary", []))
    check("湿地原座全部保留（各 12 座、未释放）", seats_ok, str(view3.get("itinerary"))[:400])
    check("湿地留一条 shortfall 台账",
          len(view3.get("continuations", [])) == 1
          and view3["continuations"][0]["status"] == "shortfall", str(view3.get("continuations"))[:300])

    # --- 权限：viewer 可查不可续排 -----------------------------------------
    print("\n[6] 权限与只读核对")
    s, denied = request("POST", f"/plans/{p1}/continue", viewer, {})
    check("viewer 续排被拒 403", s == 403, f"status={s} body={denied}")
    s, _ = request("GET", f"/plans/{p1}", viewer)
    check("viewer 可查课单 200", s == 200, f"status={s}")

    print(f"\n== 结果：{passes} 项通过，{len(failures)} 项失败 ==")
    if failures:
        for item in failures:
            print("  -", item)
        sys.exit(1)
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
