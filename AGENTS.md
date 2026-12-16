# 观策 Guance

修改后的固定验证入口见 VERIFICATION.md：先规划受影响检查，再复用原证据，只补缺项；同任务沿用稳定task_id，不通过换标识重置预算。模型试验默认关闭。不得用全套重跑或重复模型抽样代替范围判断。

前向研究续接见RESEARCH_CONTINUATION.md：收盘后按日去重采集；旧证据复用，冻结窗口齐全才打开收益。失败转交同一会话的去重修复任务，不因一批研究结束而丢掉待续接工作。

| 规则 | 由什么拦住 |
|---|---|
| 相同输入复用证据；失败/未知不盲重跑；只测受影响项并累计预算 | assistant/verification.py、verification-map.json、tests/test_verification.py |
| 普通阶段只留历史；主动通知须声明结论/本人决定/本人外部阻碍；到限保留未完成状态 | tests/test_goal_checkpoints.py的自动推送旧行为回植；test_personal_updates真实MCP拒绝进度和可自行解决缺口；test_codex_appserver |
| 数据采集日期先认领，重启不重发未知请求；前向冻结期不提前看收益，同一缺项不重复启动修复 | tests/test_research_maintenance.py实际SQLite日期/失败/修复回执；真实更新快照与原封存计划readiness回读 |

仓库：waxiliwwww/guance（私有）。个人 AI 投研与行情助手；当前ETF观察模块的实现边界仍适用。

# ETF 观察开发约定

2026-12-11 用户明确：助手代码与项目私有资料统一归属仓库，不存会话临时目录。目录与迁移约定见 ASSISTANT_STORAGE.md；assistant/提交，data/assistant/及data/research-ledger/忽略。模型登录仍由原生Codex管理。迁移不得丢聊天、绑定、个人profile或样本暴露账本，不能因更换渠道/模型重新初始化研究历史。
主动研判队列见PROACTIVE_MONITOR.md。既有行情与事件是事实输入；模型结果通过带租期任务写入，同一任务完成/回执幂等。休市不做周期研判、旧事件不补发、失败不伪装无异动，手动验收不制造市场信号。tests/test_proactive.py覆盖真实SQLite持久化、租期/幂等、收盘手动任务及HTTP权限和记录回读。

微信和 QQ 继续作为日常聊天入口。行情主动推送的现行决定、原因和验收见 [买卖提醒与观察记录](IMMEDIATE_ALERTS.md)。固定程序负责可复算信号，观察事件和研判留在看板历史记录。
| 新观察显示在行情页常驻时间线，主图不弹行情观察 | tests/immediate_browser.py 覆盖隔离持久化事件、历史记录、简短正文和手机布局 |
| 盯盘启停/心跳/研判进度读取真实状态；程序事件和智能体判断区分，平台接收不等于手机确认 | tests/assistant_monitor_browser.py 同页详情、任务/点评关联、心跳过期、渠道回执与接口失败反例 |

目标：个人本机 ETF 监控和微信提醒优先，界面直观、默认规则可调整。用户已明确授权全沪深股票和ETF筛选；不扩展到自动交易、付费源或云部署。

2026-12-10已确认扩展：优先策略研究→回测比较→图表解释→用户选定→监控提醒。可给条件化入场/退出候选，未授权自动券商交易。网页规则向导与外部AI/MCP分开陈述，不能冒充自由对话。现行研究口径和限制见RESEARCH.md。

最新用户决定：日常行情、搜索、自选分组、提醒和盘前/盘中/盘后摘要优先，以降低决策负担为目标；回测是二级入口，不占首页。新增自选默认关闭提醒，但行情继续刷新；既有监控设置迁移保留。摘要只覆盖真实自选数据，错过时段不得补写成当时记录。不能将缺数据解释为没有值得关注的变化。

模块单向依赖：market / rules / storage / notify → service → HTTP；新增 MCP 复用 service，回测复用纯 rules。UI 不复制规则，网络适配不能吞错伪造新数据。真实报价、缓存和演示严格区分。

规则回归重点：禁止未来数据、事件参数冻结、前复权一致性、数据失败不当未触发、重启去重、确认/失效、实际通知回执。界面验收从浏览器操作添加、暂停、设置和提醒记录，不只检查 DOM 存在。

不提交 data 或凭据。本机 main 保留已验证版本，功能改动使用独立分支与工作树，验证后汇回 main。初始 MVP 在新建独立目录的 feat/core-monitor 分支完成。远端私有仓库waxiliwwww/guance；经验证的改动汇入本机main后推送origin/main。

| 规则 | 由什么拦住 |
|---|---|
| 指数卡片、搜索预览和自选共用标的详情；历史及已保存的关联记录按当前代码读取。单根指数日线不能当成完整历史，不能靠收藏触发行情加载。 | tests/test_read_cache.py 与 tests/instrument_detail_browser.py 从真实浏览器点击北证50及未收藏股票，核对日周月、近5/20日统计及时间线。 |
| 跨日恢复不能用过期盘中报价覆盖最终日线；暂停和重启不补发过时提醒 | tests/test_audit.py 的原缺陷反例 |
| 行情瞬时连接失败有限重试；持续失败保留成功数据并记录报价/历史失败阶段，不将恢复时间伪作报价时间 | tests/test_market_transport.py 的瞬时/持续失败、403与坏响应、历史失败及恢复反例 |
| 交付前验证实际点击流程和状态持久化，附运行截图 | tests/browser_smoke.py + 真实本机入口回读 |
| 回测和前向监控共用因果规则；真实撮合、信号时点、快照参数可核对 | tests/test_research.py 的前缀不变、次日成交、费用、逐日前向重放及重启去重 |
| 图表、比较、选择、持久化、暂停与手机布局必须实际点击 | tests/research_browser.py；没有完成交易时显示无样本 |
| 收藏和提醒分开；分组迁移不丢自选；过期行情与错过摘要不伪装正常 | tests/test_daily.py + tests/daily_browser.py |

界面约定（2026-12-10用户再次更正）：基础能力完整不等于所有入口常驻。首页只留搜索自选、关键行情、周期、图表、用户固定指标、对比与提醒入口；管理/导出/资料/研究等低频操作归菜单。来源与操作说明按需查看，正常状态不铺教程和解释性小字；数据异常必须可见。保留左侧清单、纵向对齐副图和并排对比，不能以压小图表换清爽。复核当前页面截图，不能只以按钮功能通过为完成。

| 规则 | 由什么拦住 |
|---|---|
| 首页图表优先，低频操作收起后仍可点用 | tests/compact_browser.py：主图起始位置、噪声反例、菜单与提醒实际点击及截图；tests/daily_browser.py 完整日常流程 |

看盘交互：滚轮只滚动页面，不改变行情区间；通过＋/−按钮缩放区间，保留拖动浏览。tests/live_layout.py 实际滚轮/点击验证。

图下保留已认可小样的时间线，不改回普通动态列表：时间/圆点连线、短结论、事件类型、就近引用和新增条目淡入。按实际采集记录排序，不用虚构新闻或补写错过时段填满时间线；tests/timeline_browser.py核对顺序、引用和刷新保留。

顶部应补充图表信息：固定近5/20交易日涨幅，不随K线周期切成周/月涨幅；成交额与上一交易日同一分钟累计额比较，禁止盘中直接比较昨日全天或把外推当事实。成交总额与较昨同刻增减金额（多少亿）同时常驻，不把“绝对值”误解为只显示总额；原始报价通过明确的“行情详情”入口展开。名称、今日涨幅与现价相邻；价格线靠亮度识别，均线各用固定色且图例同色，BOLL 用较淡虚线。支撑触发点用静态光晕。桌面自选和中间行情工作区对齐，宽屏时间线与图表组等高。低频信息收起，不通过压低主副图节约空间。

| 原始报价和重复区间统计不常驻；详情、对比选择仍可点击 | tests/overview_browser.py 与 tests/visual_layers.py 实际点击与分层截图 |
| 成交额同刻对齐，缺失不是0%，近期涨幅按交易日间隔 | tests/test_overview.py |

简洁不等于隐藏入口。常用入口用可见文字命名，不能仅依赖title、悬停或让用户猜现价可点；对比中的选择标的就近可见。

竞价直接拼在分时主图左侧，共用纵轴与主副图时间轴；仅显示参考价，不注入指标/区间计算/常规CSV，不编造成交量。tests/auction_browser.py核对同屏拼接、真实指标结果不变与导出边界。

| 分时固定交易日、未来留白；历史视图刷新恢复；全天预估不混同刻差额 | tests/session_browser.py + tests/test_market_session.py；原始数据不注入展示空位 |

| 自选位于左侧；电脑窄窗口不能改成顶部清单；手机使用左侧抽屉；缩放按钮在每张图内右下角 | tests/sidebar_browser.py 覆盖1440/820/701/390px位置、选择与独立缩放 |

2026-12-10已确认：主体布局保留，补沪深A股搜索收藏；按A自选小图/分组排序、B市场背景、C动态分组/异动顺序推进。A已实现，B/C当前设计和未实施范围见DAILY.md。股票看盘不能扩大ETF回测支持范围，类型/市场核对测试见test_instruments.py，实际搜索收藏流程见stocks_browser.py。

| 市场来源失败独立、统计时间不伪造；动态观察在后台合并持久化，不冒充突破、不触发通知 | tests/test_context.py；tests/context_browser.py实际保存条件/刷新/手机/图标点击定位 |

2026-12-10：常用网页操作须提供同源HTTP/MCP。看板展示命令独立于收藏，不因AI浏览自动添加自选；点评纯文本、方案结构化。讨论草稿不自动启用，用户明确委托后直接执行。跟踪方案默认可全沪深，显示范围、进度、未判断、错误、版本和通知状态；缺数据不等于无匹配，后台条件执行不冒充模型常驻。
| 智能体操作必须实际在看板读回；方案执行和暂停、版本、未知数据、重启去重可核对 | tests/test_workbench.py + tests/workbench_browser.py经真实stdio MCP驱动已打开看板；隔离全市场覆盖证据data/workbench-fullmarket-v2.json |

| 指数常驻顶部一排；缩放按钮必须位于主图内而非整组副图底部，并跟随主图尺寸变化 | tests/market_row_browser.py验证顶部4卡片及主图改变高度后的按钮边界；sidebar_browser.py按candle_pane实际矩形核对单图/多图缩放 |

| 断源不能抹掉成功数据；按代码/周期/复权保存，刷新重启可恢复且旧数据不当新信号；标注与消息不改变行情 | tests/test_read_cache.py、test_annotations.py；cache_browser.py真实后台重启断源恢复；annotations_browser.py实际MCP画区间/点击消息/过滤时间线 |

| 指数卡片与自选小图共用sparks.js及/api/intraday，不另建取数、缓存或绘图逻辑 | tests/cache_browser.py核对同代码双挂载去重、四指数走势、断源重启恢复、颜色与手机布局 |

| 主图/小图与研究/看盘的供应商解析共用market.minute_samples/daily_bars，研究标的来自Research.capabilities | tests/test_shared_market.py拒绝同一异常数据；research能力只读测试及真实MCP/研究页回读 |

2026-12-11用户明确授权真实日线保存到私有仓库datasets/，用于离线回测；data/个人运行数据库/凭据仍不提交。顶部指数来源统一BENCHMARKS，上证/创业板/科创50/北证50；沪深成交额单独按上证+深证计算。
| datasets日线与显示缓存分开；离线新回测不取公网、数据校验失败停止 | tests/test_datasets.py；offline_research_browser.py禁止公网后真实MCP与网页创建新回测，不读取生产SQLite |

| 机器验证策略池只读导入；不相信自报passed，B未评估不合格；无固定执行器不能启用，不改变旧研究订阅 | tests/test_strategy_pool.py 固定六门槛/不可变回读/HTTP与真实stdio MCP；tests/pool_browser.py实际导入、导出、刷新与手机入口 |

| 研究任务网页/HTTP/MCP共用manager；预检不计算收益，同一冻结任务重复不重算，未知数据真实报错，无自动启用；整池updated才切换新快照，在途任务保留旧版 | tests/test_research_jobs.py实际异步/stdio MCP/HTTP/重复/重启读回/整池更新/在途冻结；tests/jobs_browser.py真实更新状态、提交、进度、摘要、导出、错误与390px |

固定离线研究任务入口与范围见RESEARCH_WORKFLOW.md。策略池导入是收件，不替代研究执行器；工作流支持研究、适用性、复现与一次新时间确认；真实已用历史不能重标未见，合成确认只证明软件机制。
| 研究矩阵不能删亏损标的，配置/代码/数据变化不能复用旧缓存，既有B不能重标未见，未知缺数不能当停牌 | tests/test_research_workflow.py + test_research_protocol.py + test_research_snapshot.py；29策略及4对照、全缓存复用、原引擎订单对齐、全局暴露与唯一候选封存验证 |

2026-12-11 用户更正：固定回测步骤，不固定标的/策略；样本池仅为预设。行情/回测/讨论同页，设置弹窗；分组置于自选标题上，独立搜索中选择新增分组；分时/日/周/月常显。低频操作收起不影响高频直达。验收见 tests/unified_browser.py 与 tests/test_selected_backtest.py。

个人适配扩展见 PROFILE_RESEARCH.md：41候选/18ETF，新增规则只在研究区；原执行器与封存不改，已有历史滚动验证不得称为新的独立OOS。逐标的失败和现金空档必须显示；未通过独立确认及个人风险适配不生成实盘仓位。HTTP/MCP/同页只读结果同源。

后续扩展与独立证据见 INDEPENDENT_RESEARCH.md：49候选；跨标的盲测与未来时间验证分开。10只新标的按预声明名单完整保留；同一确认只复用原冻结结果，失败不重开。未来封存候选不是交易建议。
| 新标的不能冒充新时间OOS；旧样本不能重标未见；未达固定未来截止日不打开收益 | tests/test_research_blind.py、原test_research_protocol.py；tests/profile_browser.py实际同页展开10只结果、29笔失败原因及stdio读回 |

2026-12-11 通用Agent：微信/QQ仅为渠道，模型与工具循环使用原生Codex；harness接口、会话/任务存储独立，观策作为工具包。架构与替换边界见AGENT_RUNTIME.md。原生会话显式UUID续接，禁止退回每轮ephemeral或伪造历史恢复。当前默认普通会话共享，盯盘独立；原有绑定、记录、profile和样本账本保留。
| 通道不被长任务阻塞、跨渠道续聊、取消与重启不重放、替换provider不混用原生会话 | tests/test_channel_dispatch.py + tests/test_agent_runtime_service.py；native会话和子Agent实证见AGENT_RUNTIME.md |
| Windows服务硬退出须终止其原生子进程树；未知会话不可静默新建 | tests/test_native_codex.py 的真实子进程/硬退出及ID反例 |

2026-12-11 日常助手扩展：生产codex provider使用原生app-server thread/resume + turn/steer，保持旧native ID，不以取消重跑冒充补充。通用附件工具独立于观策；私人附件和账本在data/assistant下。后台监督和登录启动见SUPERVISOR.md，暂停意图持久化，不重放旧任务、不结束其他来源进程。
| 运行中补充接收/拒绝/未知分开，跨渠道提问在同一会话排队并各回原聊天；旧图不串新话题、停止覆盖待下载输入 | tests/test_agent_steering.py、test_codex_appserver.py、test_channel_dispatch.py |
| 附件按本人收发，未知发送不重试，下载崩溃可恢复，内容更换不能复用旧回执 | tests/test_attachments.py含真实子进程硬退出与四种手机实收记录 |
| 监督器退出恢复有退避，外来端口不动，暂停与当前用户登录入口可撤销 | tests/test_supervisor.py真实进程终止恢复与隔离Shortcut读回 |

2026-12-11 助手人设与用户主业分开：实际ASSISTANT_PROFILE.md、PROFILE.md及skills.json仅在data私有区，prepare不覆盖人设；协作规约复用已安装SKILL.md，通过原生skill input启用。个人资料通过stdin/RPC传入，不能放到进程命令行。普通回复取消固定ACK，只可透传显式公开commentary，分析/推理/原始工具输出不可转发。
| 私有资料可独立更新且不被准备脚本覆盖；原生技能/人设走RPC；公开进展不混入内部内容 | tests/test_assistant_identity.py、test_assistant_storage.py、test_codex_appserver.py、test_channel_dispatch.py |

| 新消息继续已归档的绑定原生会话时，恢复同一ID后才启动一次turn；其他错误不能靠换会话掩盖 | tests/test_codex_appserver.py 归档恢复、权限错误、恢复失败与错误ID反例 |

| 正常收件/成功补充/附件等待不发机械回执；补充记录保留且最终答复只回原聊天 | tests/test_channel_dispatch.py 静默补充与附件等待、重启去重；旧回执回植会失败 |

| 微信QQ不转发模型过程事件；人设以接话体现，背景资料不默认复述 | test_channel_dispatch的过程消息静默与最终回复测试；真实失败会话分叉重放验收 |

| 正式渠道复用已绑定会话并保留归档选择；测试会话不得留在侧栏 | test_codex_appserver正常/取消恢复归档；测试结束核对活动列表不含副本 |

| 实例发现独立于cwd/观策；切换harness保留逻辑会话与完整历史、原生ID按provider隔离，最新属性由服务加载 | tests/test_portable_instance.py跨仓库子进程发现、往返harness与重启持久化；认证HTTP及真实双harness验收 |

| 对话基础提示仅作用于个人会话且可关闭；按需技能不丢失入口；任务中的事实、工具与监控隔离保持 | tests/test_dialogue.py + 原生base刷新测试 + 混合聊天/工具真实验收，不能仅用禁词和字数判自然度 |

| 部署更新必须等待在途任务，不用普通停止脚本取消用户工作 | restart-assistant.ps1及service drain测试（在途完成、新消息queued、恢复后继续） |

| 常驻profile索引不丢原文，具体数据可经认证接口或真实MCP按章节读最新版本；监控保留全文，旧客户端提示不得覆盖当前范围 | test_portable_instance的索引/原文热更新、test_dialogue认证properties、test_personal_property_mcp真实stdio、runtime陈旧上下文回归 |

| 持续任务只跟随明确建立的原生目标接续，普通聊天不循环；显式停止暂停目标，维护退出不得伪造用户意图；阶段更新幂等且未知发送不重放 | test_codex_appserver的同会话接续/终态/停止/SQLite重启；test_personal_updates通知与历史回读；真实两阶段文件验收 |

| 对话复测必须核对真实native前缀，失败与未知记录也复用，不能重复跑来碰运气；清理只针对测试副本 | test_dialogue_probe的未来轮次/原ID/内容变更反例、完成/失败/中断复用与同路径base变更；真实原生截断回读 |

| 已接收的中途补充进入同一逻辑历史及跨harness交接；未知/拒绝不冒称接收；历史工具独立于观策并绑定实际任务会话 | test_conversation_transcript实际SQLite/服务往返与游标、旧行为回植失败；test_personal_history_mcp真实stdio+HTTP、无业务包、错误active隔离、认证和旧记录边界 |

2026-12-16 微信和 QQ 的工具管道统一 UTF-8。观策拒绝连接时等待已有守护进程拉起并核对实例，保留手动停机，写入结果不明时先回查。见 tests/test_guance_connection.py。

2026-12-16 主图与时间线默认仅展示买卖相关信息。个人计划与前向模拟分开，条件线使用真实价格轴，出界显示方向，普通观察只在更多中主动调出，选中后定位。验证见 dashboard_retention.py、immediate_browser.py。
