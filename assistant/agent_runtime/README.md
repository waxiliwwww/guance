# 会话与任务服务 API

2026-12-11 · v1.1

服务只管理持久会话、任务、进度与provider工厂。渠道、金融工具、提醒调度和模型账户均由现有模块负责；服务不向每轮重复注入历史，不自建模型工具循环。

默认数据目录：`data/assistant/agent-runtime/`，受仓库data忽略规则保护。`runtime.sqlite`保存会话、原始prompt、最终正文、终态、原生会话ID与有序事件；`token`是本机API凭据，不打印、不入Git。loopback端口18882。由仓库助手启动脚本启动 `python assistant/agent_runtime/server.py`，可配置`--workers`（默认2，最大8），没有服务级四分钟任务超时。

除`GET /health`仅返回app_id及alive，其余接口需`Authorization: Bearer <token文件正文>`。不得把token写入用户聊天。

| 请求 | 返回或用途 |
|---|---|
| GET /status | 工作线程、active_job_ids、状态计数、provider能力 |
| POST /sessions `{key,provider,model,cwd,config?}` | `{session}`；key幂等，provider/model/cwd不符拒绝；旧config不被隐式覆盖 |
| GET /sessions?key=owner-default 或 ?id=... | `{session}`，不存在时null |
| GET /sessions | `{sessions:[...]}`，含provider/model/cwd/native_session_id/config |
| POST /sessions/update `{id,model?,config?}` | 无queued/running任务时显式更新；provider/cwd切换须新session |
| POST /jobs `{session_id,prompt,idempotency_key?,config?,output_schema?,images?}` | `{job}`，异步排队；schema只接受文件路径；相同session+幂等键不重复执行 |
| GET /jobs?id=... | `{job}`，含status/final_text/error/usage/native_session_id |
| GET /jobs?session_id=... | `{jobs:[...]}` 最近100条，原始prompt保存在SQLite，普通状态查询不返回prompt |
| POST /jobs/cancel `{id}` | 排队任务立即cancelled；运行任务先cancel_requested并通知adapter，实际结束后记终态 |
| GET /events?job_id=...&after=0 | `{events:[...],cursor}`，每次最多200事件，可增量读取 |

状态为`queued/running/completed/failed/cancelled/interrupted`。只有适配器明确完成且有非空最终正文才completed；进程退出不等于成功。事件回调立即保存native_session_id和progress。同一session严格串行，不同session在全局worker数内并行。服务重启将running标interrupted，不自动重放可能已有副作用的prompt；queued仍可执行。下一次新问题可沿已保存provider+native_session_id续聊，不再次提交旧问题。

ProviderRegistry注册工厂，RuntimeService只依赖contracts.RunRequest/RunResult及run/on_event/cancel_event，不按Codex写特殊分支。不同provider必须不同session，不能把Codex原生ID交给另一harness。两种fake provider用于合同测试，只证明替换边界，不宣称已支持其他真实产品。取消是请求并尽力停止，先前已完成的外部操作不会自动回滚。

专属验证：`python -m unittest discover -s tests -p test_agent_runtime_service.py`。原生Codex JSONL合同另由适配器测试验证；长时低耗假适配器测试不证明真实模型长任务结果。


POST /jobs/steer `{id,request_id,prompt,images?}`返回`{steer:{status,accepted,...}}`。status为accepted/not_accepted/unknown；同一request_id内容不变才复用，unknown禁止自动重放。images为最多8个本机绝对路径。steering表与job事件保存补充和回执，初始prompt不被修改。当前codex默认AppServerAdapter，原生thread/resume、turn/steer、turn/interrupt，CLI适配器保留但不自动fallback。
