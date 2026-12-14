# 主动观察与研判队列

2026-12-14 · v1.4

复用原后台行情缓存、规则事件、动态观察与跟踪方案。此模块不另取标的行情，不运行回测、不更改策略资格、不生成券商订单。模型和聊天投递由本机助手worker领取任务执行。

盘中每30分钟产生一次观察任务（每半小时最多一次，至少一只自选有当日有效报价）；模型判断无重要变化时notify=false，仅保存记录。既有新事件5秒扫描，首次启用忽略旧历史，超过3分钟的事件不补发。行情异常沿既有每日去重事件进入队列。指数后台30秒复用看板的context.quotes与持久化显示缓存，stale/refresh_error保留，不能当作有效新报价。外部新闻自动采集本模块尚未实现。

所有自选另跟踪quote_error/数据异常状态，不依赖形态提醒开关。至少两次不同checked时间的失败且跨越60秒才记录持续异常，旧缓存或重复5秒轮询不当作新失败。故障与恢复每代码每日各一条；既有数据异常已覆盖该次失败时复用，不重复造事件。有效当日报价且检查错误清除才记录数据恢复，全部标的失败仍可发源状态事件；源状态不是交易信号。snapshot.source_health可查独立检查次数、首次失败和最近检查。

任务最长有效15分钟，领取租期6分钟。一个任务只能被一个有效租期领取；worker本身应是单例。租期届满可重新领取，外部发送必须按任务ID/阶段/渠道持久化去重，未知发送不盲重发。完成写回采用领取凭证，重复complete复用原结果。主图原生事件与讨论note在同一事务写入，避免重启重复。讨论达到原300条上限时完整结果仍保存在任务表，note_status明确提示，不删除旧记录。

研判推送显示首句结论和第一条需要关注的条件。完整分析、后续条件和来源保留在看板。已经写入投递账本的消息恢复时沿用原文和原 ID。

暂停会取消待处理和正在研判的任务，迟到complete拒绝。已经完成但尚未发送的结果由worker在外发前再次核对启停，暂停后不继续主动发送；显式用户手动检查可在暂停状态单独提交。普通周期观察notify=false仅写讨论及结果，不制造主图事件或弹卡；重要notify=true、事件解读及手动研判才生成图上事件，test仅验收记录。

状态和结果在同一data/monitor.sqlite3的assistant_jobs/assistant_meta及既有settings、events中。GET `/api/assistant/monitor` 返回worker最近poll/claim/complete、队列结果和错误。主state含assistant_monitor。任务payload冻结当时已有事实，并明确尚无通过个人适配和独立未来验证的可执行策略。

POST沿原本机CSRF：

- `/api/assistant/monitor/configure`：`{"enabled":true}`
- `/api/assistant/monitor/request`：`{"kind":"manual或test","question":"..."}`，收盘亦可，test不生成市场事件。
- `/api/assistant/monitor/claim`：`{"worker":"local-assistant"}` → `{"job":null}` 或job含id、kind、created、expires、lease、lease_until、payload。
- `/api/assistant/monitor/complete`：`{"id":"...","lease":"...","result":{"analysis":"...","notify":false,"sources":[],"actions":[]}}`。analysis最多6000字，sources与actions序列化合计最多1700字；完整result可附投递回执摘要，禁止放凭据。返回note_id/event_ids与reused。
- `/api/assistant/monitor/fail`：`{"id":"...","lease":"...","error":"..."}`，明确失败不伪装无异动。
- `/api/assistant/monitor/delivery`：`{"id":"...","delivery":{"weixin":{"status":"sent","error":""},"qq":{"status":"sent","error":""}}}`，仅回填已完成任务；按渠道合并，重复更新幂等。接口回执不等于手机显示已核验。worker从snapshot.jobs恢复有效期内notify=true但缺delivery的已完成任务，依本地投递账本去重。

MCP提供get_assistant_monitor、configure_assistant_monitor、request_assistant_check。手动提交不代表已完成或已收到通知，需回读任务与通道实际回执。


## 主图信号跟踪

复用自选动态清单的走强、冲高回落和低位回升阈值。主图上方显示当前读数、阈值、状态和报价时间。交易时段两笔不同、同日且间隔不超过三分钟的有效报价从未满足变为满足时，写入一条观察事件。首次读到达标、重启、换阈值或恢复过久中断都先建立基线。每标的、条件、交易日最多一条提醒记录。当前读数回到阈值内时，主图状态回到观察中，历史事件保留。

观察事件会进入看板提醒、时间线和主图。主图工具栏下方显示当前标的最近一条触发记录，包括为什么看、接下来等什么和停止跟踪的条件。图上历史标记可点开对应记录。微信和 QQ 首条提醒直接使用同一条记录的正文。历史记录通过原有触发事实补充显示，不改写原记录、不补发旧提醒。未开启该标的提醒时只保留看板记录，不触发该事件的微信／QQ推送或额外模型研判。允许推送的事件沿原任务收件和渠道账本执行。程序条件供复核，不会启用个人策略或推导交易仓位。

每次研判从原观察任务 ID 导出固定运行请求 ID。重启、租约续领或写回丢失后先查原运行任务，完成的直接读回原结果，失败或中断保留原状态和原因。已有 DSH 用户会话的原生 Goal 自动续跑仍需单独接通，不能把定期盯盘续领当作普通聊天目标的自动续跑。
