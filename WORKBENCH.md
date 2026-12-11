# 智能体与看板工作台

当前版本：0.9.0。智能体负责讨论、调用与解释；观策后台执行保存好的条件。MCP配置本身不会让模型常驻，也不会在每个行情更新后自动调用模型。

## 一次完整使用

1. 智能体读取 `get_workbench` / `get_watchlist`，了解已有跟踪，避免重复建立。
2. 查询报价、市场背景、日线和指标，与用户讨论依据；用 `set_dashboard_view` 把标的、周期、指标或对比送到已打开的看板，约15秒轮询后生效。非自选标的只浏览，不自动收藏。
3. 用 `save_analysis` 保存点评、讨论或策略记录。正文为纯文本，在“方案与点评”及左侧“跟踪与讨论”查看；修改留版本，可用 `get_saved_revision` 查询。
4. 将能执行的部分写为 `save_tracking_plan`。只讨论时保存draft；用户明确说“按这个跟踪”即activate，不必重复确认。
5. 后台逐批检查；智能体通过 `get_workbench` 读回，用户通过“跟踪与讨论”查看范围、条件、运行进度、命中、未判断原因与通知状态。需要立即检查用 `control_tracking_plan(action='check')`。
6. 修改保存新版本，或暂停/归档。旧版本尚未发送的通知取消，不静默沿用旧条件。

## 条件与自由度

当前条件是结构化AND，支持 `>=`、`<=`，不执行任意Python或公式。智能体可自由讨论，但不能把不受支持的描述声称为已自动跟踪。

| 字段 | 含义 |
| --- | --- |
| change_pct | 相对昨收的日内涨跌幅，单位百分数 |
| amount | 报价时累计成交额，元 |
| turnover_pct | 换手率，百分数 |
| retreat_pct / rebound_pct | 较日高回落 / 较日低回升幅度，百分数 |
| ma5/10/20/60_distance_pct | 现价相对前一完成交易日该均线的距离百分数 |
| boll_lower/upper_distance_pct | 现价相对前一完成交易日BOLL下/上轨的距离百分数 |
| rsi14 / macd_hist | 前一完成日线的RSI14 / MACD柱，后者为价格单位 |

均线/BOLL距离为 `(现价 ÷ 指标值 - 1) × 100`；使用前日完成指标，且核验复权基准。不是盘中实时滚动日线指标。多日连续企稳、复杂形态时序、任意公式、新闻触发、主题语义分类尚不能直接写入这套条件。原形态监控和已回测策略订阅仍可通过既有工具使用。

例如“日内回落到−1.5%至−1.0%，仍在前日MA20附近上方1%以内”可表达为：

```json
[
  {"field":"change_pct","op":">=","value":-1.5},
  {"field":"change_pct","op":"<=","value":-1.0},
  {"field":"ma20_distance_pct","op":">=","value":0},
  {"field":"ma20_distance_pct","op":"<=","value":1}
]
```

这只定义采样时刻的位置，不代表已经验证“企稳”。讨论理由保存在thesis；需要额外确认的步骤保留为分析或另用已适配的形态/研究规则。

## 范围、调度与数据

- scope：`all` 全部沪深股票和ETF（默认）、`watchlist` 当前自选、`group` 当前手动分组、`codes` 明确候选池。分组/自选在每轮开始重新读取；codes是固定池，最多500只。
- kind：`all`、`stock`、`etf`；可用 `name_contains` 限定报价名称关键字，不冒充完整行业分类。
- 全市场间隔至少900秒，指定池至少30秒；实际为上一轮结束后再间隔，自动执行仅交易时段。显式启用/立即检查可在收盘后记录当日快照，收盘快照不推送为盘中提醒。
- 每个方案必须有到期日，同时最多5个启用方案。暂停和到期停止新检查/取消未发送通知；数据总开关暂停通知时，方案观察仍可记录。
- 通达信目录读取沪深全分页、核对数量；ETF候选再用腾讯名称检查，非ETF基金单独排除。目录按当日缓存。报价每批60只，历史指标先用报价条件缩小范围再逐只请求，因此全市场复杂指标可能明显慢于简单报价条件。
- 每轮显示total/checked/valid/unknown/excluded；全市场是不同时间逐批报价，不是同一瞬间的截面。检查未完成或存在unknown时，不得称“全部没有匹配”。可看unknown_samples了解缺项。
- 2026-12-10隔离真实报价核验：7,841候选，6,963有效，531非ETF基金排除，347报价/数据未判断；约两分钟，仅代表这次环境，不保证未来覆盖或耗时。
- 命中按方案版本/代码/交易日期去重，持续满足不会重复微信；同一轮新增命中合并为一条微信摘要，完整个股记录留看板，避免全市场命中刷屏；修改条件创建新版本。notify=false仅记录。未配置微信时平台不会成功发送；平台接收与手机送达分开。

## 工具与接口

| 操作 | MCP | HTTP |
| --- | --- | --- |
| 四个大盘指数入口 | get_benchmarks | GET /api/benchmarks |
| 任意标的报价 | get_quote | GET /api/quote |
| 收藏/移除/形态开关/置顶分组 | manage_watchlist | POST /api/watch/add、remove、update、organize |
| 手动分组 | manage_group | POST /api/group |
| 涨跌幅提醒 | manage_price_alert | POST /api/price-alert |
| 总开关/形态参数 | configure_monitoring | POST /api/settings |
| 立即形态检查 | refresh_monitoring | POST /api/check |
| 看板标的/周期/指标/比较/清单筛选 | set_dashboard_view | POST /api/workbench/view |
| 点评/讨论/策略记录增改删 | save_analysis | POST /api/workbench/note |
| 方案创建或修改 | save_tracking_plan | POST /api/workbench/plan |
| 启用/暂停/归档/立即检查 | control_tracking_plan | POST /api/workbench/plan 或 check |
| 读回工作台与能力字段 | get_workbench | GET /api/workbench |
| 查询历史版本 | get_saved_revision | GET /api/workbench/revision |

写HTTP沿用本机Host/Origin及X-App-Token校验，MCP适配层自动处理。看板展示命令带唯一ID，只应用一次，之后用户仍可手动调整；刷新页面会恢复最近一份远程展示指令。当前为一个本机共享工作台，多浏览器会看到同一展示命令，没有多用户隔离。

## 保留与取消

保存点评不会创建提醒；保存草稿不会启动任务；浏览标的不会收藏。移除自选取消原自选提醒，但不取消单独codes/all方案；独立方案须在工作台暂停，避免把看板收藏与执行任务混成一件事。方案状态、版本、命中和通知记录均可查询。

网页可创建、编辑、启用、暂停和归档方案，查看命中并点开标的；支持记录和编辑讨论。当前最多保存100方案、300点评；命中列表页面展示前100条，完整结果由API/MCP查询。当前运行结果保存在方案中，版本修改保存旧快照；逐轮完整结果尚非永久全量归档，已触发事件保存在事件表。

## 大盘走势
左侧“大盘走势”入口提供sh000001上证指数、sz399006创业板指、sh000688科创50、bj899050北证50。点选看图或最多3个并排，分时/分钟/日周月年共用图表接口；不加入个人收藏，不显示基金资料或伪造指数盘口。指数通过带市场前缀的代码查询，000001仍代表深市平安银行。智能体可用get_benchmarks取得默认清单，再调用get_quote/get_chart/set_dashboard_view。应用设置菜单可“恢复手动看盘”，或调用reset_dashboard_view清除展示指令。


## 图上的方案与消息
智能体用save_chart_annotation写入具体区间：kind为entry_zone（买入关注）、exit_zone（退出参考）、support、resistance。low/high为边界；basis=change_pct时相对reference_date已核验昨收，保存时冻结该基准；也可使用明确价格。expires标明适用期，body说明触发前提、失效条件和依据。标注本身不会创建提醒；需要跟踪时另外建立并启用方案。旧的纯文字点评不自动猜测转换成买卖区间。

图上用淡色区间/水平线与简短标签，点击标签展开依据。超出可见价格范围时显示带上下箭头的标签，避免把区间画到错误价格上；复权不兼容时不强行绘制。后复权不画原始价格标注，仍可从“更多→图上方案与消息”查看。跨日百分数仍以原参考日为基准，不自动改写。

新闻kind=news，必须提供source_url与带时区的published_at，source注明提供方，正文区分事实和推断。按发布时间标到对应分时/K线，点击可读正文并打开来源；图表未覆盖该时段时只在时间线显示，不把盘后新闻塞到盘中。该机制是智能体写入，不是已接入自动采集；工具不独立证明新闻真假，也不把时间相近当成确定涨跌因果。

时间线只保留明确条件触发、方案变更、图上方案与有来源的关联消息；普通涨跌快照、例行盘后回顾和数据异常日志退出时间线。数据异常仍在相应行情区域可见。

## 离线与缓存语义
get_chart/get_quote/市场背景可返回stale=true、data_as_of、refresh_error等元信息，表示保留的历史记录。使用者应展示来源时间，不用这些记录声称新触发。回测与后台监控仍使用原数据边界，不把展示缓存静默转成实时输入。应用从未成功取得且没有旧记录的周期可能仍为空；已有日线可选择查看，已丢失的旧分时无法凭空补齐。

智能体已形成明确区间时，应调用save_chart_annotation落图，不能仅保存为文字点评；跟踪条件用独立方案启用。新闻可传impact=positive/negative/neutral/unknown，图上“偏利好/偏利空”为提供者研判，不是事实保证；图上最多3条消息标签，其余见时间线或消息列表。

研究能力与本机数据目录统一通过 `get_research_capabilities` 查询；`compare_etf_strategies` 开放与网页相同的小数比例 commission/slippage，`get_research(include_data=True)` 可返回完整输入与结果。现为四只ETF的日线支撑策略；新回测支持auto/local/online；local读取datasets日线，不联网也可创建新记录，auto在线失败回退本地，online失败停止。结果标明实际数据覆盖和指纹，不能将全市场筛选说成任意策略全市场回测。
