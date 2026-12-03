# 野课 · 自然教育团体课程编排

北门自然教育馆的 9 人研学组从预约邮件抄录学校人数、年龄和入离场时间，再用两张表核对教具位与跨场地转场。相关课程集中在同一主题，池岸和工作室之间常排得太紧，另一所学校确认后表格里的旧余位还会继续流转。

野课接收团体需求和已开放班次，计算可执行课单，交给馆方审核占位。馆方能释放原课单，后续团体可按恢复的余位确认。班次与学校均为合成示例。

## 启动

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl http://localhost:18394/health
```

通过 `http://localhost:18394` 的网关访问，直连后端为 `http://localhost:19394`，PostgreSQL 映射端口为 `17894`。接口合约在 `GET /openapi.json`。调用 `POST /auth/login` 并提交 `{"username":"operator","password":"operator-wangxu-demo"}`，后续请求使用 `Authorization: Bearer <token>`。

| 账号 | 演示口令 | 操作 |
| --- | --- | --- |
| viewer | viewer-wangxu-demo | 查询课程、班次余位、团体需求和课单 |
| operator | operator-wangxu-demo | 登记团体，提交 worker 编排 |
| admin | admin-wangxu-demo | 运营权限、审核占位、释放课单、读取审计 |

## 团体晨班剧本

1. 08:00 档案员读 `GET /lessons` 与 `GET /slots?day=2026-12-06`，核对课程及当天余位。
2. 08:10 核对 `GET /cohorts/HEMIAO-6`。禾苗小学团体 16 人、8–10 岁，08:50 入场、11:40 前离开，要求无台阶，偏好水与植物。
3. 08:12 运营向 `POST /cohorts/HEMIAO-6/plans` 发送空 JSON 对象，轮询 `/jobs/{id}` 取得课单编号。
4. 08:13 通过 `GET /plans/{plan_id}` 检查首排与实际选课。优先两节水主题课的初排换成 09:00 池岸观察、09:50 种子拓印，两活动间有 15 分钟，其中 12 分钟留给转场。
5. 08:20 运营登记同一时间来访的宁浦自然小组并生成候选。管理员向 `POST /plans/{禾苗课单}/book` 发送空对象，两个 26 人班次各为禾苗小学预留 16 位。
6. 08:22 宁浦课单依赖的两班因此各剩 10 位，发布时收到容量冲突。其提案保持 `review`，馆方能继续检查。
7. 08:45 禾苗接驳延期，管理员在 `POST /plans/{禾苗课单}/release` 填写 `{"reason":"禾苗小学接驳延期"}`。容量恢复，管理员可重新发布宁浦课单。
8. 09:00 核对 `GET /plans?state=booked`，并向学校发出账号系统之外的课单通知。

## 首排、重排和容量口径

排除未开放、超出访问窗口、不适龄、无台阶要求未满足及余位不足的班次。首排的学习适配分等于 (8 × 兴趣覆盖比例 + 0.6 ÷ (1 + 年龄中点距离))。覆盖比例按学校填写的标签数计算。

重排对按开始时间排列的 2–3 节组合检查课程互异、互不重叠和最短转场。可行组合按适配分之和、主题数乘 5、剩余等候分钟乘 −0.035 计算总分，同分取较早与编号字典序较小的结果。算法精确比较不超过 100 个合规候选；超过上限会返回缩短访问时段的提示。排不满请求节数时返回 `shortfall` 和已找到的最长可行建议，馆方不能直接确认。

预订时先锁定团体和目标班次，再以当前余位复核状态并一次性写入所有占位；不同团体争同一班次也经过该检查。释放保留原记录并把座位重新计入余量。课程内容和日程来自馆方预载的合成目录，演示日为 2026-12-06。当前跨场地转场分钟为固定馆内路径数据。

## 中途报停与课单续排

研学团上到一半、后续班次临时停开时，对**已确认（booked）课单**走续排换课，而不是释放原单重排。新增迁移 `migrations/013_continuation.sql` 与 `domain/continuation.py`、`domain/replan_routes.py`：

1. 馆方先登记报停 `POST /slot-suspensions`（`{slot_code, reported_minute, reason}`，`reported_minute` 为自零点分钟；登记同时把班次置为 `open=false`），并登记已开课进度 `POST /slot-progress`（`{slot_code, started_minute, dispersed_minute?}`，散场缺省回落班次 `ends`）。查询用 `GET /slot-suspensions?day=` 与 `GET /slot-progress?day=`。
2. 运营/管理员调用 `POST /plans/{plan_id}/continue`，可带 `{"idempotency_key":"...","report_minute":560,"note":"..."}`。
3. **已开课照留**：有进度记录的原单班次全部保留，沿用已占座位（不重新核容量、不新增占位）；最后一节已开课班次为锚点，取其场地。
4. **转场时刻**：锚点出发的首段转场以 `origin = max(报停时刻, 锚点散场时刻)` 为起点，再加 `itinerary_search` 里的固定馆内路径分钟（同场地 5、池岸↔实验室 12 等）；其余相邻边仍按 `右班 starts − 左班 ends − 转场分钟` 校验。报停时刻取本单被报停班次的最大 `reported_minute`，也可用请求体 `report_minute` 覆盖。
5. **候选与排序**：补位班仍须通过开放、访问窗口、适龄、无台阶与余位硬过滤；保留的原班把本单已占 headcount 加回余位再校验。必须排满原定节数（2–3 节）。可行课单的比较键为 `(-保住的原班次数, -全单原编排分, 各节开始时刻序列, 班次编号序列)`；编排分沿用首排公式 `Σ适配分 + 5×主题数 − 0.035×空闲分钟`（转场空闲按第 4 步口径计算），同分取较早与编号字典序较小。
6. **排不齐就原单原座**：找不到满节数可行单时返回 `continuation.status="shortfall"` 与提示，不改动 `wild_plan_slots` 和任何座位，只写一条 `shortfall` 台账。
7. **换妥只退换下的座**：成功时在同一事务内把换下班次的课单位次置 `removed`（`position` 清空留痕），仅把本单在这些班次上 `released_at IS NULL` 的占位置为释放；补上的班次写为 `origin='added'` 的当前位次并按团体人数占座；保留班的占位行原样不动。续排事务对当天全部班次按 `code ORDER BY ... FOR UPDATE` 加锁，与预订/释放的按编号加锁同序，**两团同时提交也按提交时现有余位串行换课**，不会超售。
8. **重试不重复换座**：请求带相同 `idempotency_key` 时直接回放原台账（响应 `replayed=true`）；不带键的裸重试在“最近一次续排已 applied 且当前课单班次上没有新报停”时也回放最近台账。
9. **查课单核对换下/补上**：`GET /plans/{plan_id}` 的 `itinerary` 只含当前班次并带 `origin`（`original`/`added`）与 `continuation_id`，新增 `continuations` 数组逐条给出 `status`、`kept_codes`、`removed_codes`、`added_codes`、`result_codes`、`anchor_slot_code`、`report_minute`、`dispersal_minute`、`origin_minute` 与 `score`；另有 `GET /plans/{plan_id}/continuations`。

一键剧本（合成数据：禾苗 16 人 `[LENS-0900, SEED-0950]` 中 LENS 已开课、SEED 报停，续排为 `[LENS-0900, MESH-0940]`；宁浦 8 人 `[RIDGE-0800, BARK-1015]` 与禾苗**并发**争同一 MESH 24 座（16+8 恰好占满）；湿地三团因报停 10:00 晚于锚点 09:40 散场而 shortfall 保原座）：

```sh
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_replan_world --reset
docker compose exec -T backend sh -c 'API_BASE=http://127.0.0.1:8000 python -m scripts.replan_demo'
```

`replan_demo` 仅用标准库，也可在宿主机对 `http://localhost:19394`（直连后端）或 `http://localhost:18394`（网关）运行；它含 44 项断言（并发、余位、幂等重试、shortfall、viewer 403）。服务层与并发容量竞争另有 pytest：`DATABASE_URL=postgresql://wangxu:wangxu-local-only@localhost:17894/wangxu_test pytest backend/tests`（需先建 `wangxu_test` 库）。

## 运维

| 模块 | 实现 |
| --- | --- |
| API、鉴权、审计 | FastAPI 与 JWT，`backend/main.py`、`backend/core/` |
| 业务词汇 | `domain/contracts.py` 的 `Interest`、`PlanState`；与 `migrations/011_school_groups.sql`、`migrations/012_field_itineraries.sql` 中的值同步 |
| 课程编排与占位 | `domain/itinerary_search.py`、`domain/bookings.py`、`domain/continuation.py`、PostgreSQL 16 |
| 任务与代理 | Python 3.11.2 worker、Redis 7 健康状态、Nginx 网关 |

Compose 启动 gateway、backend、worker、db、redis。运行 `docker compose ps` 确认服务，`docker compose logs backend worker` 排查。开发机安装 `backend/requirements.txt`，在 `backend/` 运行 `uvicorn main:app --reload`，另设 `DATABASE_URL`、`JWT_SECRET` 与 `REDIS_URL`。Compose 端口使用 `GATEWAY_PORT`、`BACKEND_PORT`、`DB_PORT`，自动演示数据使用 `SEED_DEMO`。在共享环境部署前请改用独立口令及密钥。清理环境时使用 `docker compose down -v`。

MIT 许可。详见 [LICENSE](LICENSE)。
