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

## 运维

| 模块 | 实现 |
| --- | --- |
| API、鉴权、审计 | FastAPI 与 JWT，`backend/main.py`、`backend/core/` |
| 业务词汇 | `domain/contracts.py` 的 `Interest`、`PlanState`；与 `migrations/011_school_groups.sql`、`migrations/012_field_itineraries.sql` 中的值同步 |
| 课程编排与占位 | `domain/itinerary_search.py`、`domain/bookings.py`、PostgreSQL 16 |
| 任务与代理 | Python 3.11.2 worker、Redis 7 健康状态、Nginx 网关 |

Compose 启动 gateway、backend、worker、db、redis。运行 `docker compose ps` 确认服务，`docker compose logs backend worker` 排查。开发机安装 `backend/requirements.txt`，在 `backend/` 运行 `uvicorn main:app --reload`，另设 `DATABASE_URL`、`JWT_SECRET` 与 `REDIS_URL`。Compose 端口使用 `GATEWAY_PORT`、`BACKEND_PORT`、`DB_PORT`，自动演示数据使用 `SEED_DEMO`。在共享环境部署前请改用独立口令及密钥。清理环境时使用 `docker compose down -v`。

MIT 许可。详见 [LICENSE](LICENSE)。
