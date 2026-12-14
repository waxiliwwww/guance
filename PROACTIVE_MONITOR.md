# 主动观察与研判队列

2026-12-14 · v1.5

复用原后台行情缓存、规则事件、动态观察与跟踪方案。此模块不另取标的行情，不运行回测、不更改策略资格、不生成券商订单。模型由本机助手 worker 领取执行。行情自动观察仅呈现在看板历史记录。

盘中每30分钟产生一次观察任务（每半小时最多一次，至少一只自选有当日有效报价）；模型判断无重要变化时notify=false，仅保存记录。既有新事件5秒扫描，首次启用忽略旧历史，超过3分钟的事件不补发。行情异常沿既有每日去重事件进入队列。指数后台30秒复用看板的context.quotes与持久化显示缓存，stale/refresh_error保留，不能当作有效新报价。外部新闻自动采集本模块尚未实现。

所有自选另跟踪quote_error/数据异常状态，不依赖形态提醒开关。至少两次不同checked时间的失败且跨越60秒才记录持续异常，旧缓存或重复5秒轮询不当作新失败。故障与恢复每代码每日各一条；既有数据异常已覆盖该次失败时复用，不重复造事件。有效当日报价且检查错误清除才记录数据恢复，全部标的失败仍可写入源状态记录。snapshot.source_health可查独立检查次数、首次失败和最近检查。

任务最长有效15分钟，领取租期6分钟。一个任务只能被一个有效租期领取；worker本身应是单例。租期届满可重新领取，外部发送必须按任务ID/阶段/渠道持久化去重，未知发送不盲重发。完成写回采用领取凭证，重复complete复用原结果。主图原生事件与讨论note在同一事务写入，避免重启重复。讨论达到原300条上限时完整结果仍保存在任务表，note_status明确提示，不删除旧记录。

当前策略池尚未提供通过独立验证的可执行适配器与个人仓位计划，因此所有行情观察均只保存。主动买卖推送须有方向、价位、数量或目标仓位和核心理由。手动发起的通道测试可发送并保留回执。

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


## 历史观察

动态清单继续按既有阈值记录走强、冲高回落和低位回升。两笔有效报价跨过阈值后保存事件，每个标的、条件、交易日最多一次。主图「更多 → 历史记录」显示简短观察，原始事件和研判证据仍保存在数据库。

每次研判从原观察任务 ID 导出固定运行请求 ID。重启、租约续领或写回丢失后先查原运行任务，完成的直接读回原结果，失败或中断保留原状态和原因。已有 DSH 用户会话的原生 Goal 自动续跑仍需单独接通，不能把定期盯盘续领当作普通聊天目标的自动续跑。
