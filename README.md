# 观策 Guance

个人 AI 投研与行情助手。从少量自选的看盘、条件提醒和策略验证开始，逐步把“发现变化 → 分析依据 → 讨论策略 → 回测 → 跟踪”连起来。

当前软件版本 **v0.11.11**。文档修订于 2026-12-15。

## 微信／QQ通用助手

微信与QQ共用个人助手的逻辑会话，使用原生Codex模型与工具循环；观策是其中一组投研工具。支持文件与图片、运行中补充、原生Goal持续任务、累计额度和结果通知。角色及日常对话默认随仓库安装，已有私有配置不会被更新覆盖。

新机器运行 `powershell -NoProfile -ExecutionPolicy Bypass -File .\setup-assistant.ps1`（详见 [助手安装与默认配置](ASSISTANT_INSTALL.md)），登录本机Codex账号并绑定微信／QQ后使用。个人profile、聊天历史、研究证据和绑定凭据不提交Git；只clone能获得代码与默认角色，恢复本人旧资料和逻辑会话需按[私有迁移流程](PRIVATE_MIGRATION.md)导入私有迁移包。跨机器无法仅靠一个原生会话UUID恢复Codex本地历史，迁移入口会保留逻辑历史并显式交接。

日常说话直接发送；明确长任务使用 `/goal 具体任务`。任务运行中可补充，运行中的新 `/goal` 在同一会话排队。`任务进度` 可读保存结果和用量；`停止` 请求停止。预算到限后普通聊天仍可单轮回复，追加额度须明确授权并留账。


## 现在能做什么

| 能力 | 当前实现 |
| --- | --- |
| 搜索与自选 | 沪深 A 股及场内 ETF，支持名称、代码、拼音；收藏、分组、置顶和排序，收藏默认不开提醒 |
| 日常看盘 | 分时、分钟 K、日/周/月/年 K；盘口、近 5/20 日涨跌、区间统计与 CSV 导出 |
| 指标与对比 | MA、BOLL、VOL、MACD、RSI、KDJ、ATR、CCI、ROC、OBV；单标的最多 10 项、最多 3 标的并排且各最多 3 项 |
| 集合竞价 | 接在分时图左侧；独立标明来源，仅展示已核验的参考价 |
| 市场背景 | 顶部四指数点位/涨跌幅/分时小图（与自选共用组件）、市场涨跌家数、行业强弱、沪深成交额；不同来源的时间精度单独说明 |
| 成交额比较 | 当前总额＋预计全天较昨增减；历史充分且 10:00 后才估算，收盘使用实际值 |
| 条件提醒 | 按日内涨跌幅设置条件；支持支撑附近预警和后续企稳确认；普通观察只记入时间线 |
| 动态清单 | 自选内“今日走强、冲高回落、低位回升”，阈值可调；真实观察写入时间线，持续满足合并记录 |
| 策略研究 | 对比接近支撑与企稳确认两种入场方式，展示收益、回撤、交易与验证区间；选定后可订阅跟踪 |
| 固定ETF研究流程 | 29套策略＋4个对照；15代表/4持仓/18并集，版本化快照、并行缓存、唯一候选封存及一次新时间确认；无自动实盘启用 |
| 对话与看板联动 | 智能体可收藏分组、设置提醒、切换标的/周期/指标/对比，保存点评讨论；看板可见跟踪方案、进度和通知记录 |
| 持续筛选 | 全沪深或指定池，明确条件组合、草稿/启用/暂停/到期，后台执行，来源异常与无匹配分开 |
| AI 工具接口 | 独立 HTTP API、MCP stdio / Streamable HTTP；附研究技能说明 |

桌面采用左侧自选、右侧大图；手机宽度使用左侧抽屉。主副图时间对齐，多指标保持可读高度；缩放用图内按钮，滚轮滚动页面。

**AI 的当前边界：**外部 AI 可以通过 MCP 查数据、调用回测和读取研究记录。内置摘要与动态清单由规则生成；外部AI可把自己的点评和策略讨论保存到看板。最上面常驻四个指数卡片，显示点位和红绿涨跌幅，点击查看走势；左侧“大盘走势”仍支持并排比较。网页内自由对话、通达信/同花顺公式导入、微信文章阅读及新闻综合研判尚未实现。

## 启动与日常使用

推荐环境：Windows、Python 3.13（当前验证环境）；启动器最低检查 Python 3.10，第三方依赖在其他版本上的兼容性需另行验证。

```powershell
git clone https://github.com/waxiliwwww/guance.git
cd guance
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
```

也可双击 **打开观策.vbs**。首次启动会创建项目内 `.venv`，并联网安装 `requirements-market.txt` 中的竞价适配依赖。之后打开 <http://127.0.0.1:18765/>，重复启动会核对目录、版本并复用后台。

日常操作：**搜索 → 收藏 → 分组 → 看图 → 需要时开启提醒**。设置 → 盯盘与推送可调整盘中研判时间、触发事件、同类事件冷却、盘后权限、当日次数和费用上限。微信和 QQ 都勾选时只发到最后收到本人消息的一端，单选时固定渠道。发“关闭推送”或“恢复推送”可保留原订阅切换开关。渠道选择不改变聊天回复和原会话任务交付。

关闭网页后，独立后台仍运行；电脑休眠、关机或退出后台后暂停监控。可通过 install-login-startup.ps1 配置当前用户登录后启动（见 SUPERVISOR.md）。网页适配手机尺寸，但服务仅监听本机地址，尚不支持手机远程连接。

### 回测与 MCP 依赖

基础启动器只准备行情依赖，回测与 MCP 需额外安装：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-research.txt
```

打开 <http://127.0.0.1:18765/research> 使用研究页面。原两种形态回测适配 `159516`、`518880`、`518850`、`513120`；新增“固定ETF研究任务”使用19资产冻结快照，范围、依赖、重复使用及异常处理见 [固定研究流程](RESEARCH_WORKFLOW.md) 和 [快照更新](RESEARCH_SNAPSHOT.md)。股票看盘支持范围不等于ETF回测支持范围。

开发时也可直接运行后台：

```powershell
.\.venv\Scripts\python.exe -m etfmonitor.server --port 18765
```

## 当前架构

一个本机应用后台承担监控与存储，网页和外部 AI 共用它。没有另设云服务或独立数据库服务。

```mermaid
flowchart TD
    UI[浏览器：HTML / CSS / JavaScript + KLineCharts] -->|HTTP 请求与响应| HTTP[server.py：本机 HTTP 服务]
    AI[外部 AI / Agent] -->|stdio 或 Streamable HTTP| MCP[mcp_server.py：MCP 适配层]
    MCP -->|调用同一个本机 HTTP 服务| HTTP
    HTTP --> S[service.py：Monitor 应用服务与后台调度]
    S --> Q[market.py / auction.py / market_context.py：数据适配]
    Q --> F[腾讯 / 东方财富 / 通达信 / 新浪 / 乐咕乐股]
    S --> D[desk.py：图表、指标、统计、涨跌幅提醒]
    S --> R[rules.py / strategy.py / research.py：形态与回测]
    R --> AQ[AKQuant：模拟交易执行]
    R --> DS[datasets.py：仓库离线日线与校验]
    R --> J[research_jobs.py：同源任务与恢复]
    J --> W[research_workflow.py：固定策略核算与缓存]
    W --> P[research_protocol.py：封存与全局样本使用记录]
    J --> U[research_snapshot.py：不可变整池更新]
    S --> M[movements.py / daily.py：动态清单与时间线摘要]
    S --> DB[storage.py：SQLite 与本机缓存]
    S --> N[assistant/notifications.py 微信与 QQ]
```

箭头表示调用关系，返回数据沿原调用路径回传。接口层负责请求与响应，规则和数据计算放在 Python 模块中；页面不复制交易规则，MCP 不另起一套监控数据库。页面按需请求图表和市场背景，后台监控不依赖页面保持打开。

### 一条提醒如何发生

以“某 ETF 日内涨幅达到 +2%”为例：

1. 网页保存条件，经本机 HTTP 服务写入 SQLite。
2. 后台约每 30 秒获取自选报价，数据适配层统一价格、时间、代码和单位。
3. 检查交易时段、报价时间和昨收基准；有效报价达到条件才生成提醒记录，同一条件每日去重。
4. 网页刷新后读取记录。获准外发的后台通知按设置选择微信和 QQ，分渠道保存平台回执。

形态监控另有默认约 5 分钟的检查周期，利用此前完成日线识别支撑，在预警时保存支撑和参数，后续按冻结基准判断确认或失效。动态清单是观察记录，不自动触发微信通知。

### 文件各自负责什么

| 位置 | 职责 |
| --- | --- |
| `web/` | 看板、图表交互、设置与研究页面；原生 JavaScript，无前端构建步骤 |
| `web/vendor/` | 本地打包的 KLineCharts 9.8.12 及许可 |
| `etfmonitor/server.py` | Python 标准库 `ThreadingHTTPServer`；静态页面、API、本机 Host/Origin/会话校验 |
| `etfmonitor/service.py` | 组合各模块，管理报价轮询、形态检查、通知发送和启停 |
| `etfmonitor/market.py` | 腾讯搜索、报价及历史数据，规范证券代码、价格和时间 |
| `etfmonitor/auction.py`、`market_context.py` | 竞价适配，以及指数、市场统计、行业背景 |
| `etfmonitor/desk.py` | 周期聚合、指标序列、区间统计、成交额比较与涨跌幅提醒 |
| `etfmonitor/rules.py`、`strategy.py` | 支撑、预警、确认及策略推进规则 |
| `etfmonitor/research.py` | 历史回放、AKQuant 撮合、比较报告、研究快照及订阅 |
| `etfmonitor/movements.py`、`daily.py` | 自选动态条件、观察合并和时段摘要 |
| `etfmonitor/storage.py`、`notify.py` | SQLite 持久化和旧通知接口兼容 |
| `etfmonitor/workbench.py`、`universe.py` | 对话工作台、版本记录、独立跟踪调度与沪深目录/批量报价 |
| `etfmonitor/mcp_server.py` | 将 HTTP 能力包装为 AI 可调用的工具 |
| `skills/etf-research/` | 外部宿主可采用的策略研究协作说明 |

## 数据、状态与可靠性

常规行情主要来自腾讯公开接口；竞价优先东方财富，失败时使用通达信个人研究源。市场背景另用新浪行业分类和乐咕乐股统计。并非所有数据都有备用源，也不能保证免费源连续可用。

- `data/monitor.sqlite3`：自选、手动分组、设置、提醒、动态观察、研究记录及行情缓存。
- `data/auction/`：核验后的当日竞价缓存；跨日不复用。
- `data/pushplus.dpapi`：Windows 当前用户保护的通知凭据；也支持 `ETF_PUSHPLUS_TOKEN` 环境变量。
- 浏览器 `localStorage`：指标偏好、周期、缩放位置及清单筛选等显示状态。

`data/`、`.venv/` 和日志不提交到 Git。升级时保留自己的 `data/`；DPAPI 凭据不能视为可直接迁移到另一台机器或账户的明文配置。

成功取得的图表、小图、报价和市场背景会保存到SQLite的display_cache。断源时继续显示最近成功记录，标明数据截至时间和更新失败；刷新、重启可恢复。旧版本已有且口径明确的日线也可恢复；没有记录的分时不会凭空生成，可改看保存日线。展示缓存独立于信号输入，监控仍要求有效新行情。无效或过期数据与“未触发”分开处理。竞价只用于展示，不注入常规指标或 CSV；预警基准被冻结，重启读取既有记录去重。通知超时可能结果未知，不盲目重发；平台接收不代表手机实际送达。

成交额全天估算基于过去完整交易日同刻成交比例的中位数，属于粗估。研究采用有限历史日线，分开发与留出验证区间，考虑费用与滑点；历史胜率不代表未来上涨概率。具体规则和口径见 [日常功能说明](DAILY.md) 与 [研究说明](RESEARCH.md)。

## AI / Agent 接入

先启动 `18765` 后台，再启动 MCP 适配进程。在项目目录中执行：

```powershell
# 标准输入输出，由宿主 AI 启动此命令
.\.venv\Scripts\python.exe -m etfmonitor.mcp_server

# 或单独提供 Streamable HTTP
.\.venv\Scripts\python.exe -m etfmonitor.mcp_server --transport streamable-http --port 18766
```

HTTP MCP 地址为 `http://127.0.0.1:18766/mcp`。stdio 宿主将工作目录设为仓库根目录，或配置相应的 Python 模块查找路径。MCP 服务依赖已运行的应用后台，自身不承担行情轮询。完整操作、条件字段、默认全市场范围与执行边界见 [智能体工作台](WORKBENCH.md)，实际工具函数及参数见 [MCP工具清单](MCP_TOOLS.md)。

| 工具 | 用途 |
| --- | --- |
| `search_instruments`、`get_watchlist` | 搜索和读取已有关注、研究、提醒 |
| `get_chart`、`get_interval_statistics` | 查询行情、指标与区间表现 |
| `get_market_overview`、`get_etf_auction` | 单标的成交额/近期表现与竞价 |
| `get_market_context`、`get_watchlist_movements` | 市场背景和自选动态观察 |
| `get_benchmarks` | 四个主要指数入口，指数使用带市场前缀的代码，不与股票代码混淆 |
| `get_quote`、`manage_watchlist`、`manage_group`、`manage_price_alert` | 当前报价、自选分组和提醒操作 |
| `save_chart_annotation` | 把具体买入/退出关注区、支撑压力及带来源和发布时间的消息标到主图；不自动交易 |
| `get_workbench`、`set_dashboard_view`、`save_analysis` | 查看任务、联动图表、保存点评讨论 |
| `save_tracking_plan`、`control_tracking_plan`、`get_saved_revision` | 保存、执行、暂停及核对跟踪方案版本 |
| `configure_monitoring`、`refresh_monitoring` | 总开关、形态参数与立即检查 |
| `set_movement_thresholds` | 修改动态清单阈值 |
| `compare_etf_strategies`、`get_research` | 执行回测、读取保存的研究 |
| `activate_strategy`、`pause_strategy` | 用户选定后启用或暂停策略跟踪 |

普通程序可直接使用对应 HTTP API，例如：

```text
GET /api/search?q=半导体
GET /api/chart?code=159516&period=day&adjust=qfq
GET /api/overview?code=159516
GET /api/market-context
GET /api/movements
GET /api/interval?code=159516&start=2026-11-01&end=2026-12-09
```

写接口需读取 `/api/state` 的本机会话令牌，并在 `X-App-Token` 请求头中提交；接口清单以 [server.py](etfmonitor/server.py) 和 [mcp_server.py](etfmonitor/mcp_server.py) 为准。目前没有 OpenAPI 自动生成或通用插件注册机制；扩展点是已有模块和接口边界。

## 开发与验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

0.9.2通过176项自动化测试；固定任务经真实网页/HTTP/40工具stdio MCP核验，持仓660格和代表2475格完整运行及全缓存复用，独立离线包660格结果逐项一致。旧版0.9.0曾通过99项自动化测试，另经真实stdio MCP驱动浏览器核对操作与看板联动。`tests/` 另有浏览器脚本，覆盖搜索收藏、分组、提醒、图表、手机尺寸、竞价和交互状态；这类脚本需要 Playwright 与 Chrome，其中部分依赖隔离测试服务和真实网络，不属于上述单元测试命令。

已验证本机流程和手机尺寸排版；连续交易日运行、手机实际微信送达、全新机器安装仍需进一步验证。应用没有券商连接或自动下单。

开发采用独立工作树，验证后汇入本机 `main` 再推送；已发布基线标签保持不动。当前阶段优先完善真实数据与日常流程，再逐步增加网页 AI 对话、指标公式适配、策略沉淀和更丰富的数据来源。

## 依赖与许可边界

- 图表：KLineCharts 9.8.12，本地保留 Apache-2.0 许可。
- 回测：AKQuant 0.4.19；AI 接口：MCP Python SDK 2.3.0。
- 免费竞价备用：eltdx 3.3.8，其个人非商业研究许可限制仍适用，不因仓库私有而扩大使用范围。
- 数据接口的可用性和使用范围依各提供方约定；当前仓库用于个人本机研究。

入口复用检查、回测边界及本机数据位置见 [入口与复用检查](ARCHITECTURE_AUDIT.md)。智能体可先调用 `get_research_capabilities` 查询能力与本机数据，再运行或读取研究。


## 断网回测与仓库数据

`datasets/`随仓库保存四只已适配ETF各640根真实日线，截止2026-12-10；复制或克隆仓库后无需原机器的运行数据库。网页研究页在“调整策略与成本 → 数据来源”选“只用本地数据”；智能体调用 `compare_etf_strategies(code="159516", data_mode="local")` 即可离线创建新回测。默认auto先联网更新，失败回退本地；online模式失败停止。结果明确实际起止日、来源、复权和指纹，不将旧数据当成当前行情。数据格式、更新和Git同步说明见 [离线日线数据](datasets/README.md)。

顶部默认指数为上证、创业板、科创50、北证50；代码分别为sh000001、sz399006、sh000688、bj899050。沪深总成交额仍单独按上证＋深证计算，不叠加创业板、科创板造成重复。


## 同页回测入口（0.9.3）

首页保留左侧自选，右侧使用行情、回测、跟踪讨论三个页签，搜索独立放在顶部；搜索结果可直接选择收藏分组。分时、日线、周线、月线常显，其他周期和管理操作按需展开。设置在当前页弹窗打开。

固定的是“选择标的和策略 → 冻结数据与参数 → 检查数据 → 同一执行器扣费计算 → 比较收益/回撤/胜率/盈亏比/连续亏损 → 保存与复现”过程。样本池只是批量选择预设。首页回测默认适用性，可输入一只或多只已有快照的ETF并选择策略；研究验证模式另行展开。当前18只交易ETF可选，债券作为配置对照，未准备的数据明确拒绝，不能用别的标的替代。已有历史结果不会因换入口成为新样本。

HTTP/MCP任务请求可传 `codes: ["159516"]` 替代 `profile`，两者不能同时指定不同选择。管理器从当前核验快照生成不可变输入清单，再调用既有执行器；同数据、参数和策略重复运行复用结果。核心计算版本、候选封存和研究门槛不变。

验收：`test_selected_backtest.py` 核对代码选择、冻结身份、真实计算与分组原子保存；`unified_browser.py` 实际搜索分组、四周期、两次不同标的/策略回测、重复复用、导出、同页讨论与设置、电脑和手机布局。


## 个人适配研究扩展（0.9.4）

同页回测中的“个人适配验证”读取41策略（原29+新增12）、4对照、18ETF的冻结比较、逐标的适配及年度滚动检验。新增规则仍在研究区，不进入原29套可执行注册表、不改封存。运行与限制见 PROFILE_RESEARCH.md。

助手的自动表达学习、经验记录、撤销和迁移机制见 [自我改进说明](SELF_IMPROVEMENT.md)。

### 2026-12-15 · 机会与判断复盘

决策中心 → 判断复盘。随规则盯盘开关，每个工作日 13:30、15:01 起各扫描一次沪深基金目录，腾讯有效 ETF 报价分批获得。仅研究，不发提示、不自动下单。成交额至少一亿元、上涨且靠近日内高点（振幅上四分之一）的前八名按涨幅进入日线复核。要求高于二十日均价，近五日和二十日均跑赢 510300，按两者较小的超额排序，按 ETF 前名称去重取前三。有效与已排除非 ETF 合计不到目录九成时，另列部分覆盖样本。行情缺失不填零。这些数值是初筛假设，不是验证通过的交易规则。

筛选和自动研判分别记录。每来源每天每代码保留第一次明确方向，旧文本、无变化或未点名的判断不计。下一交易日开盘到第五个交易日收盘，以前复权数据对照 510300，看弱记反向差，持平不算命中。不扣交易费，不代表账户收益。缺数据保留待核对。收盘后复核，盘前及收盘沿用原模型调用，不增加预算。历史压力比较只读开发期逐笔记录，正式前向计划、期满时间与准入规则保持原样。
