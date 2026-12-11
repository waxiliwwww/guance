# 本机ETF研究任务入口 0.1.0

已有研究页 `/research` 的“固定ETF研究任务”折叠区提供数据检查、后台提交、进度、摘要、任务记录和JSON导出。首页和原有两方案研究、策略池及订阅行为保持原样。规则目录为29套固定策略、4个自动加入的对照；默认探索使用15只代表ETF，每组10万元，从2024-01-01到快照截止日。适用性可使用4只个人ETF样本，不把该小池当成一般市场发现样本；恢复历史任务保留其原request。

`ResearchJobs` 是网页、HTTP、MCP共用的任务管理器，直接调用research_workflow.make_plan/quality/run，不复制回测、选优或确认逻辑。正式数据默认项目datasets/research_v2；运行记录放在既有data/research_jobs。样本暴露账本仍使用research_protocol.default_ledger的统一位置，换任务输出目录不会获得“新样本”身份。测试可在构造器注入临时snapshot和ledger，HTTP/MCP不接受覆盖路径。

“更新已收盘数据”是用户单次触发的异步整池更新，不运行策略、不写样本暴露、无定时自动任务。共用research_snapshot.update_snapshot；版本保存在data/research_jobs/snapshots，原datasets不覆盖。只有updated且实际整池资产、来源父哈希、主日历/新增覆盖及固定runtime均校验通过，才保存active_snapshot.json；capabilities及下一plan采用新版本。needs_action_review/source_unavailable/history_revision/no_completed_bars等状态保留原版并明确显示，证据文件存在不代表成功。

每次提交还保存source.json并把当时的快照路径传给后台run；即使运行中切换了活动快照，原任务仍读取自己的冻结版本。重新创建manager会读回活动版本指针；指针超出本机versions目录或manifest哈希不一致时拒绝使用，不静默降级伪装最新。

## 使用过程

1. 选探索比较、适用性、复现或新时间段确认，再选样本池和区间。非确认阶段可比较全部29套或指定固定规则。历史样本仍保留已使用身份。
2. “检查数据与任务量”只检查固定程序、原始数据、公司行动、日历和任务配置，不计算策略收益、不写暴露账本。
3. “提交研究任务”后立即取得任务编号。后台按冻结计划执行，页面显示queued/running及实际格子进度；完成后读压力成本摘要和真实错误。JSON导出包含冻结计划、质量检查、状态、摘要、结果及选择封存。
4. 同一冻结请求运行中或已完成时，重复提交读回同一任务，不再调用run。代码、运行版本、数据、资金或配置变化会生成不同计划。正常失败后再次明确提交可由原workflow验证后复用已保存格子。
5. 新时间段确认只能传程序产生的selection_id，不能自由改候选。必须沿用同名单/资金/执行身份，并使用探索结束之后且统一账本未暴露的时间段；不足的新数据会真实拒绝。当前旧快照不冒充新的独立确认。

历史六门槛通过不意味着已做新时间确认，更不意味着允许执行交易。所有入口均execution_allowed=false，不订阅、不通知、不连接证券账户。

## 同源接口

| HTTP | MCP |
| --- | --- |
| GET /api/research/jobs/capabilities | get_research_job_capabilities() |
| POST /api/research/jobs/refresh，空对象 | refresh_research_data() |
| GET /api/research/jobs/refresh?id=更新编号 | get_research_data_refresh(refresh_id) |
| POST /api/research/jobs/plan | plan_research_job(request_config) |
| POST /api/research/jobs/submit | submit_research_job(request_config,workers=4) |
| GET /api/research/jobs | get_research_jobs() |
| GET /api/research/jobs/job?id=任务编号 | get_research_jobs(job_id) |
| GET /api/research/jobs/export?id=任务编号 | export_research_job(job_id) |

POST沿用本机会话token；plan请求体为`{"request":CONFIG}`，submit为`{"request":CONFIG,"workers":4}`。并行数限1至4，拒绝额外的输入目录/账本覆盖字段。plan默认只返回规范请求、代码、策略/对照/窗口/格子数、质量摘要和核心指纹，不把数千格完整计划灌入智能体上下文；完整plan在本机任务文件及显式export中。普通CONFIG示例：

```json
{"mode":"applicability","profile":"holdings","strategies":"all","start":"2024-01-01","end":"2026-12-10","capital_per_pair":100000}
```

确认CONFIG将strategies替换为selection_id；编号必须来自本机程序的探索封存，不能手工杜撰。capabilities返回实际样本池、可用数据状态、29套策略和4个对照。get返回冻结请求、状态、进度、摘要及封存；export还返回完整result报告。底层逐格净值/交易/订单保存在任务cells目录中，不塞进普通轮询响应。

get与export校验冻结计划ID及完成结果哈希。摘要显示自然交易样本数，较纯债净收益差以百分点展示。读取到另一个进程/上次运行留下的running记录、当前没有运行线程时，会明确附上“已保存状态、需核实原执行者”，不私自删除锁或假装恢复。此版本没有强制取消或自动重启旧任务接口。

metadata为合成测试的输入会标成synthetic_software_test，并在页面与摘要明确显示“合成数据软件验证，不代表真实回测结论”。测试快照不会因进入同一工作流就被包装成真实市场验收。

## 已做验证

`python -m unittest discover -s tests -p test_research_jobs.py -v`：9项真实集成，包含固定引擎执行、同一任务幂等、结果哈希、重新创建manager读回、真实stdio MCP提交/更新后HTTP读回、质量错误及禁止账本/代码覆盖；实际快照模块完整另存后切换新版本、在途旧任务仍使用旧版、非updated各状态和伪updated未真正补数据均不切换。

`python tests/jobs_browser.py`：独立无头Chrome，临时合成snapshot与临时账本，实际点击预检、异步提交、进度、完成摘要、导出、重复提交不重算、区间错误、刷新恢复和390px；另点更新按钮，验证行动待核、没有新完整日线、真实模块完整另存、活动截止日变化和旧任务保留原版。更新provider/行动资料均为注入的合成数据，不冒充真实全池联网更新。截图与结果在data/jobs-verification；不碰18765正式实例、不写统一正式账本、不发送通知。
