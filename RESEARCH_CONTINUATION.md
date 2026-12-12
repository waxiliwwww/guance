# 研究自动续接

版本：1 · 2026-12-12

现有 monitor_worker 中的独立线程每分钟检查一次私有 research-maintenance/settings.json。enabled=true 时，工作日北京时间16:10后按日期原子认领一次整池完整日线更新，复用既有 research_jobs 的不可变版本、公司行动审查和历史改写检查；休市无新日线保留原快照。收集不调用模型、不运行收益回测，也不发送阶段通知。

日期回执在请求前持久化。重启和重复检查复用原refresh_id；发送结果未知时不重复POST，失去更新线程的原任务记为unknown。新日期是新的数据检查，不能作为重跑同一历史策略的理由。

更新成功后核对现有 independent_research/latest.json 指向的封存计划及数据前缀，原候选、费用、门槛与截止日保持冻结。只有整个既定时间窗口齐全时才打开收益结果；提前检查不计算中期通过率，不因表现好而提前验收。评估前持久化一次性回执；未知评估先核查原件，完整结果验证摘要后复用。最终结果沿既有幂等通知账本发送，不自动启用策略或填仓位。

auto_repair=true 时，输入或前缀检查失败会转交同一owner-default会话的有限修复任务。按错误事实指纹去重，不因换日期而反复启动同一模型任务；失败原件和任务ID保留，未知提交不盲重发。修复任务沿已有执行边界及验证工具，只处理受影响部分，不能修改封存策略或放宽标准。

私有数据统一放 data/assistant/research-maintenance/：settings.json、日期/修复回执SQLite、status.json、heartbeat.json和最终前向结果。get_assistant_status 返回 research_continuation，可区分工作线程心跳、数据截止日、固定目标期和待修复项目。关闭enabled可停止后续调度，已保留的研究与证据继续存在。

已正式登记的私有候选通过data/assistant/research-maintenance/registered.json接入同一收盘检查。入口源码SHA、封存plan id及正式账本三者一致才检查数据；固定期满前不执行收益，期满后沿既有一次性结果回执复用，并通过持久化outbox发送结论。当前登记：市场参与度入场过滤，6ETF+债券，2026-12-14至2027-12-31。
