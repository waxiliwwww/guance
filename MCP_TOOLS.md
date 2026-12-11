# MCP工具清单

0.9.2。共40个工具（原29个、策略池3个、研究任务及数据更新8个）。参数以连接时返回的JSON Schema为准。

流程见[智能体工作台](WORKBENCH.md)，数据见[离线日线数据](datasets/README.md)。

| 工具 | 用途 |
| --- | --- |
| `manage_watchlist` | 收藏(add)、移除(remove)、开关形态提醒(update)、分组置顶(organize) |
| `manage_group` | 创建、重命名或移除手动分组，移除分组保留自选 |
| `manage_price_alert` | 设置/删除日内涨跌幅提醒 |
| `save_chart_annotation` | 主图写入/修改/删除买入关注区entry_zone、退出参考区exit_zone、支撑support、压力resistance、关联消息news |
| `get_workbench` | 查看方案、执行进度/错误/命中、点评讨论及展示命令 |
| `get_saved_revision` | 读取plan/note的已保存版本，核对旧条件、讨论原文与执行结果 |
| `set_dashboard_view` | 联动已打开看板，约15秒内切换标的、周期和指标 |
| `reset_dashboard_view` | 清除远程展示指令，恢复手动看盘，不删除收藏、点评或方案 |
| `save_analysis` | 在看板保存点评commentary、讨论discussion或策略strategy；纯文本，注明来源 |
| `save_tracking_plan` | 保存明确条件方案 |
| `control_tracking_plan` | activate/pause/archive控制方案；check立即异步检查，get_workbench读取进度 |
| `configure_monitoring` | 设置通知/监控总开关，不停止行情展示 |
| `get_quote` | 查询任意支持标的当前报价、涨跌基准、五档、量额和源时间，不要求先收藏；stale=True为保留报价，查看timestamp/data_as_of，不当成新行情 |
| `refresh_monitoring` | 请求立即检查已有形态监控；跟踪方案用control_tracking_plan(check) |
| `get_benchmarks` | 大盘默认指数代码：sh000001上证、sz399006创业板、sh000688科创50、bj899050北证50；可传get_quote/get_chart/set_dashboard_view |
| `get_market_context` | 主要指数、市场涨跌家数、行业强弱 |
| `get_watchlist_movements` | 仅自选动态清单和当日实际观察记录，含阈值、首次/最近观察时间；不是买卖信号，不发送通知 |
| `set_movement_thresholds` | 修改自选动态清单阈值，单位百分数；不改变提醒或交易设置 |
| `search_instruments` | 按名称、6位代码或拼音首字母搜索沪深A股和场内ETF，返回代码、市场、名称和类型；不自动收藏或启用提醒 |
| `get_market_overview` | 近5/20日涨幅与成交额 |
| `get_etf_auction` | ETF当日竞价参考价；保留原始采样时刻、来源、失败原因与缓存标识 |
| `get_chart` | 真实K线及10种指标，带时间/复权/来源 |
| `get_interval_statistics` | 指定日期区间涨幅/收盘最大回撤/成交量 |
| `get_watchlist` | 查询关注ETF、策略订阅、提醒和最近研究 |
| `get_research_capabilities` | 查询可回测ETF、默认参数、本机缓存、仓库离线数据集及已保存研究；不会取行情或启动回测 |
| `get_research_job_capabilities` | 查询29套固定策略/4个对照、实际样本池、截止日、阶段和数据包状态 |
| `refresh_research_data` | 用户单次触发全池已收盘原始数据更新；只有完整updated才切换独立新快照 |
| `get_research_data_refresh` | 读取更新真实状态与issues；行动待核、断源、历史修订、无新完整日线均不假装成功 |
| `plan_research_job` | 数据与任务量预检，不计算收益、不写样本暴露 |
| `submit_research_job` | 同源后台执行冻结任务；同一已运行/完成任务重复提交不重算 |
| `resume_research_job` | 按原job_id、原计划及原快照续跑；已有OS锁运行者时只读进度，原代码/输入变化则拒绝 |
| `get_research_jobs` | 列任务；传job_id读真实进度、错误、摘要及程序封存 |
| `export_research_job` | 导出冻结计划、质量、状态、摘要、结果和选择封存；不启用交易 |
| `get_strategy_pool` | 列出只读机器验证记录/固定资格口径；传record_id取完整指标、A/B评估和证据 |
| `import_strategy_pool_record` | 导入不可变JSON，服务端重算六门槛；不注册执行器或发送通知 |
| `activate_pool_strategy` | 独立池启用入口；当前无经验证执行适配器，明确拒绝，原研究订阅不受影响 |
| `compare_etf_strategies` | 日线回测接近支撑与企稳确认两方案 |
| `get_research` | 读取已保存研究的参数、数据指纹、交易和验证结果，无需在线行情 |
| `activate_strategy` | 用户明确选定已回测方案后启用监控；替换该ETF订阅 |
| `pause_strategy` | 暂停该ETF的策略提醒，保留研究和历史 |

<details>
<summary>manage_watchlist 参数与说明</summary>

收藏(add)、移除(remove)、开关形态提醒(update)、分组置顶(organize)。收藏默认不启用提醒；移除会停止关联监控。

```json
{
  "properties": {
    "action": {
      "title": "Action",
      "type": "string"
    },
    "code": {
      "title": "Code",
      "type": "string"
    },
    "enabled": {
      "default": false,
      "title": "Enabled",
      "type": "boolean"
    },
    "mode": {
      "default": "both",
      "title": "Mode",
      "type": "string"
    },
    "group": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Group"
    },
    "pinned": {
      "anyOf": [
        {
          "type": "boolean"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Pinned"
    }
  },
  "required": [
    "action",
    "code"
  ],
  "type": "object",
  "title": "manage_watchlistArguments"
}
```

</details>

<details>
<summary>manage_group 参数与说明</summary>

创建、重命名或移除手动分组，移除分组保留自选。

```json
{
  "properties": {
    "name": {
      "title": "Name",
      "type": "string"
    },
    "new_name": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "New Name"
    },
    "remove": {
      "default": false,
      "title": "Remove",
      "type": "boolean"
    }
  },
  "required": [
    "name"
  ],
  "type": "object",
  "title": "manage_groupArguments"
}
```

</details>

<details>
<summary>manage_price_alert 参数与说明</summary>

设置/删除日内涨跌幅提醒。先收藏；direction=above/below，value百分数，expires=YYYY-MM-DD。不自动开启形态提醒。

```json
{
  "properties": {
    "code": {
      "title": "Code",
      "type": "string"
    },
    "value": {
      "default": 2.0,
      "title": "Value",
      "type": "number"
    },
    "direction": {
      "default": "above",
      "title": "Direction",
      "type": "string"
    },
    "expires": {
      "default": "",
      "title": "Expires",
      "type": "string"
    },
    "id": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Id"
    },
    "delete": {
      "default": false,
      "title": "Delete",
      "type": "boolean"
    }
  },
  "required": [
    "code"
  ],
  "type": "object",
  "title": "manage_price_alertArguments"
}
```

</details>

<details>
<summary>save_chart_annotation 参数与说明</summary>

主图写入/修改/删除买入关注区entry_zone、退出参考区exit_zone、支撑support、压力resistance、关联消息news。区间low/high，basis=change_pct（相对reference_date已核验昨收，百分数）或price；expires有效日。必须写具体条件和依据到body，标注不自动创建提醒/交易。news仅写重要且直接相关消息，必须含来源URL和带时区发布时间；impact=positive/negative/neutral/unknown为影响研判（不是事实保证），写明已核验的事实与推断，不能把时间相近包装成确定涨跌原因。get_workbench读取标注；传id更新或delete。

```json
{
  "properties": {
    "code": {
      "title": "Code",
      "type": "string"
    },
    "kind": {
      "title": "Kind",
      "type": "string"
    },
    "title": {
      "title": "Title",
      "type": "string"
    },
    "body": {
      "title": "Body",
      "type": "string"
    },
    "basis": {
      "default": "change_pct",
      "title": "Basis",
      "type": "string"
    },
    "low": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Low"
    },
    "high": {
      "anyOf": [
        {
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "High"
    },
    "reference_date": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Reference Date"
    },
    "expires": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Expires"
    },
    "source": {
      "default": "外部智能体",
      "title": "Source",
      "type": "string"
    },
    "source_url": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Source Url"
    },
    "published_at": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Published At"
    },
    "id": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Id"
    },
    "delete": {
      "default": false,
      "title": "Delete",
      "type": "boolean"
    },
    "impact": {
      "default": "unknown",
      "title": "Impact",
      "type": "string"
    }
  },
  "required": [
    "code",
    "kind",
    "title",
    "body"
  ],
  "type": "object",
  "title": "save_chart_annotationArguments"
}
```

</details>

<details>
<summary>get_workbench 参数与说明</summary>

查看方案、执行进度/错误/命中、点评讨论及展示命令。capabilities列出可执行条件。不要将未完成或unknown称没有机会。

```json
{
  "properties": {},
  "type": "object",
  "title": "get_workbenchArguments"
}
```

</details>

<details>
<summary>get_saved_revision 参数与说明</summary>

读取plan/note的已保存版本，核对旧条件、讨论原文与执行结果。

```json
{
  "properties": {
    "kind": {
      "title": "Kind",
      "type": "string"
    },
    "id": {
      "title": "Id",
      "type": "string"
    },
    "revision": {
      "title": "Revision",
      "type": "integer"
    }
  },
  "required": [
    "kind",
    "id",
    "revision"
  ],
  "type": "object",
  "title": "get_saved_revisionArguments"
}
```

</details>

<details>
<summary>set_dashboard_view 参数与说明</summary>

联动已打开看板，约15秒内切换标的、周期和指标。single1只/最多10指标；compare最多3只/3指标。浏览不自动收藏。

```json
{
  "properties": {
    "codes": {
      "items": {
        "type": "string"
      },
      "title": "Codes",
      "type": "array"
    },
    "mode": {
      "default": "single",
      "title": "Mode",
      "type": "string"
    },
    "period": {
      "default": "intraday",
      "title": "Period",
      "type": "string"
    },
    "indicators": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Indicators"
    },
    "adjust": {
      "default": "qfq",
      "title": "Adjust",
      "type": "string"
    },
    "axis": {
      "default": "percent",
      "title": "Axis",
      "type": "string"
    },
    "list_group": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "List Group"
    },
    "list_sort": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "List Sort"
    },
    "list_filter": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "List Filter"
    }
  },
  "required": [
    "codes"
  ],
  "type": "object",
  "title": "set_dashboard_viewArguments"
}
```

</details>

<details>
<summary>reset_dashboard_view 参数与说明</summary>

清除远程展示指令，恢复手动看盘，不删除收藏、点评或方案。

```json
{
  "properties": {},
  "type": "object",
  "title": "reset_dashboard_viewArguments"
}
```

</details>

<details>
<summary>save_analysis 参数与说明</summary>

在看板保存点评commentary、讨论discussion或策略strategy；纯文本，注明来源。传id更新/删除。观点不自动成为执行条件。

```json
{
  "properties": {
    "title": {
      "title": "Title",
      "type": "string"
    },
    "body": {
      "title": "Body",
      "type": "string"
    },
    "codes": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Codes"
    },
    "kind": {
      "default": "commentary",
      "title": "Kind",
      "type": "string"
    },
    "source": {
      "default": "外部智能体",
      "title": "Source",
      "type": "string"
    },
    "id": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Id"
    },
    "delete": {
      "default": false,
      "title": "Delete",
      "type": "boolean"
    }
  },
  "required": [
    "title",
    "body"
  ],
  "type": "object",
  "title": "save_analysisArguments"
}
```

</details>

<details>
<summary>save_tracking_plan 参数与说明</summary>

保存明确条件方案。仅用户明确委托跟踪才activate=True，否则草稿。scope=all/watchlist/group/codes。conditions为AND列表，每项field/op/value；op>=或<=，field见get_workbench.capabilities（涨跌幅/均线距离百分数，amount元，RSI/MACD前日完成日线）。全市场最短900秒，逐批筛选，有进度/未判断；不保证逐笔实时。expires必填YYYY-MM-DD。notify决定命中后微信；同方案版本每标的每日去重。修改创建新版本，不执行任意代码。

```json
{
  "properties": {
    "title": {
      "title": "Title",
      "type": "string"
    },
    "thesis": {
      "title": "Thesis",
      "type": "string"
    },
    "conditions": {
      "items": {
        "additionalProperties": true,
        "type": "object"
      },
      "title": "Conditions",
      "type": "array"
    },
    "scope": {
      "default": "all",
      "title": "Scope",
      "type": "string"
    },
    "codes": {
      "anyOf": [
        {
          "items": {
            "type": "string"
          },
          "type": "array"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Codes"
    },
    "group": {
      "default": "",
      "title": "Group",
      "type": "string"
    },
    "kind": {
      "default": "all",
      "title": "Kind",
      "type": "string"
    },
    "interval_seconds": {
      "default": 900,
      "title": "Interval Seconds",
      "type": "integer"
    },
    "expires": {
      "default": "",
      "title": "Expires",
      "type": "string"
    },
    "notify": {
      "default": false,
      "title": "Notify",
      "type": "boolean"
    },
    "activate": {
      "default": false,
      "title": "Activate",
      "type": "boolean"
    },
    "id": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Id"
    },
    "name_contains": {
      "default": "",
      "title": "Name Contains",
      "type": "string"
    }
  },
  "required": [
    "title",
    "thesis",
    "conditions"
  ],
  "type": "object",
  "title": "save_tracking_planArguments"
}
```

</details>

<details>
<summary>control_tracking_plan 参数与说明</summary>

activate/pause/archive控制方案；check立即异步检查，get_workbench读取进度。启用须有用户明确委托。

```json
{
  "properties": {
    "id": {
      "title": "Id",
      "type": "string"
    },
    "action": {
      "title": "Action",
      "type": "string"
    }
  },
  "required": [
    "id",
    "action"
  ],
  "type": "object",
  "title": "control_tracking_planArguments"
}
```

</details>

<details>
<summary>configure_monitoring 参数与说明</summary>

设置通知/监控总开关，不停止行情展示。暂停时方案观察继续但不推微信。

```json
{
  "properties": {
    "enabled": {
      "title": "Enabled",
      "type": "boolean"
    },
    "parameters": {
      "anyOf": [
        {
          "additionalProperties": true,
          "type": "object"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Parameters"
    }
  },
  "required": [
    "enabled"
  ],
  "type": "object",
  "title": "configure_monitoringArguments"
}
```

</details>

<details>
<summary>get_quote 参数与说明</summary>

查询任意支持标的当前报价、涨跌基准、五档、量额和源时间，不要求先收藏；stale=True为保留报价，查看timestamp/data_as_of，不当成新行情。

```json
{
  "properties": {
    "code": {
      "title": "Code",
      "type": "string"
    }
  },
  "required": [
    "code"
  ],
  "type": "object",
  "title": "get_quoteArguments"
}
```

</details>

<details>
<summary>refresh_monitoring 参数与说明</summary>

请求立即检查已有形态监控；跟踪方案用control_tracking_plan(check)。

```json
{
  "properties": {},
  "type": "object",
  "title": "refresh_monitoringArguments"
}
```

</details>

<details>
<summary>get_benchmarks 参数与说明</summary>

大盘默认指数代码：sh000001上证、sz399006创业板、sh000688科创50、bj899050北证50；可传get_quote/get_chart/set_dashboard_view。不把上证与平安银行000001混淆。

```json
{
  "properties": {},
  "type": "object",
  "title": "get_benchmarksArguments"
}
```

</details>

<details>
<summary>get_market_context 参数与说明</summary>

主要指数、市场涨跌家数、行业强弱。分项返回来源、可用性、日期精度；行业源未提供行情时间，不冒充实时；分项stale=True时为已保存记录。

```json
{
  "properties": {},
  "type": "object",
  "title": "get_market_contextArguments"
}
```

</details>

<details>
<summary>get_watchlist_movements 参数与说明</summary>

仅自选动态清单和当日实际观察记录，含阈值、首次/最近观察时间；不是买卖信号，不发送通知。

```json
{
  "properties": {},
  "type": "object",
  "title": "get_watchlist_movementsArguments"
}
```

</details>

<details>
<summary>set_movement_thresholds 参数与说明</summary>

修改自选动态清单阈值，单位百分数；不改变提醒或交易设置。

```json
{
  "properties": {
    "strong": {
      "default": 2.0,
      "title": "Strong",
      "type": "number"
    },
    "retreat": {
      "default": 1.5,
      "title": "Retreat",
      "type": "number"
    },
    "rebound": {
      "default": 1.5,
      "title": "Rebound",
      "type": "number"
    }
  },
  "type": "object",
  "title": "set_movement_thresholdsArguments"
}
```

</details>

<details>
<summary>search_instruments 参数与说明</summary>

按名称、6位代码或拼音首字母搜索沪深A股和场内ETF，返回代码、市场、名称和类型；不自动收藏或启用提醒。

```json
{
  "properties": {
    "query": {
      "title": "Query",
      "type": "string"
    }
  },
  "required": [
    "query"
  ],
  "type": "object",
  "title": "search_instrumentsArguments"
}
```

</details>

<details>
<summary>get_market_overview 参数与说明</summary>

近5/20日涨幅与成交额。activity.current_amount/change_amount是同刻累计额/较昨同刻增减；activity.forecast是历史轮廓法全天粗估，含available、total、change_amount、样本数与依据，actual表示收盘实际值。金额单位元。

```json
{
  "properties": {
    "code": {
      "title": "Code",
      "type": "string"
    }
  },
  "required": [
    "code"
  ],
  "type": "object",
  "title": "get_market_overviewArguments"
}
```

</details>

<details>
<summary>get_etf_auction 参数与说明</summary>

ETF当日竞价参考价；保留原始采样时刻、来源、失败原因与缓存标识。东方财富优先、通达信个人研究源备用；未经核验的成交快照不返回。

```json
{
  "properties": {
    "code": {
      "title": "Code",
      "type": "string"
    }
  },
  "required": [
    "code"
  ],
  "type": "object",
  "title": "get_etf_auctionArguments"
}
```

</details>

<details>
<summary>get_chart 参数与说明</summary>

真实K线及10种指标，带时间/复权/来源。period=intraday,1,5,15,30,60,day,week,month,year。含stale、data_as_of与refresh_error；断源返回上次成功缓存，旧数据仅供查看，不当成新行情触发。未完成K线不可冒充收盘信号。

```json
{
  "properties": {
    "code": {
      "title": "Code",
      "type": "string"
    },
    "period": {
      "default": "day",
      "title": "Period",
      "type": "string"
    },
    "adjust": {
      "default": "qfq",
      "title": "Adjust",
      "type": "string"
    }
  },
  "required": [
    "code"
  ],
  "type": "object",
  "title": "get_chartArguments"
}
```

</details>

<details>
<summary>get_interval_statistics 参数与说明</summary>

指定日期区间涨幅/收盘最大回撤/成交量。首根收盘至末根收盘口径；返回实际覆盖范围。

```json
{
  "properties": {
    "code": {
      "title": "Code",
      "type": "string"
    },
    "start": {
      "title": "Start",
      "type": "string"
    },
    "end": {
      "title": "End",
      "type": "string"
    },
    "adjust": {
      "default": "qfq",
      "title": "Adjust",
      "type": "string"
    },
    "period": {
      "default": "day",
      "title": "Period",
      "type": "string"
    }
  },
  "required": [
    "code",
    "start",
    "end"
  ],
  "type": "object",
  "title": "get_interval_statisticsArguments"
}
```

</details>

<details>
<summary>get_watchlist 参数与说明</summary>

查询关注ETF、策略订阅、提醒和最近研究。不返回凭据。

```json
{
  "properties": {},
  "type": "object",
  "title": "get_watchlistArguments"
}
```

</details>

<details>
<summary>get_research_capabilities 参数与说明</summary>

查询可回测ETF、默认参数、本机缓存、仓库离线数据集及已保存研究；不会取行情或启动回测。data_modes说明auto/local/online选法。

```json
{
  "properties": {},
  "type": "object",
  "title": "get_research_capabilitiesArguments"
}
```

</details>

<details>
<summary>compare_etf_strategies 参数与说明</summary>

日线回测接近支撑与企稳确认两方案。data_mode=auto先联网更新并保存数据、失败用本地；local只读仓库数据，离线也能创建新回测；online失败报错。结果含来源/截止日期/指纹。标的见get_research_capabilities，不支持任意公式。commission/slippage为小数比例（.0003=万3），与网页同口径。胜率为历史统计。

```json
{
  "properties": {
    "code": {
      "title": "Code",
      "type": "string"
    },
    "mode": {
      "default": "pullback",
      "title": "Mode",
      "type": "string"
    },
    "band_atr": {
      "default": 0.5,
      "title": "Band Atr",
      "type": "number"
    },
    "confirm_days": {
      "default": 3,
      "title": "Confirm Days",
      "type": "integer"
    },
    "hold_days": {
      "default": 10,
      "title": "Hold Days",
      "type": "integer"
    },
    "target_atr": {
      "default": 2.0,
      "title": "Target Atr",
      "type": "number"
    },
    "commission": {
      "default": 0.0003,
      "title": "Commission",
      "type": "number"
    },
    "slippage": {
      "default": 0.0002,
      "title": "Slippage",
      "type": "number"
    },
    "data_mode": {
      "default": "auto",
      "title": "Data Mode",
      "type": "string"
    }
  },
  "required": [
    "code"
  ],
  "type": "object",
  "title": "compare_etf_strategiesArguments"
}
```

</details>

<details>
<summary>get_research 参数与说明</summary>

读取已保存研究的参数、数据指纹、交易和验证结果，无需在线行情。include_data=True返回完整原始日线/净值/信号，默认精简。

```json
{
  "properties": {
    "run_id": {
      "title": "Run Id",
      "type": "string"
    },
    "include_data": {
      "default": false,
      "title": "Include Data",
      "type": "boolean"
    }
  },
  "required": [
    "run_id"
  ],
  "type": "object",
  "title": "get_researchArguments"
}
```

</details>

<details>
<summary>activate_strategy 参数与说明</summary>

用户明确选定已回测方案后启用监控；替换该ETF订阅。variant=near或confirmed。不会下单。

```json
{
  "properties": {
    "run_id": {
      "title": "Run Id",
      "type": "string"
    },
    "variant": {
      "title": "Variant",
      "type": "string"
    }
  },
  "required": [
    "run_id",
    "variant"
  ],
  "type": "object",
  "title": "activate_strategyArguments"
}
```

</details>

<details>
<summary>pause_strategy 参数与说明</summary>

暂停该ETF的策略提醒，保留研究和历史。

```json
{
  "properties": {
    "code": {
      "title": "Code",
      "type": "string"
    }
  },
  "required": [
    "code"
  ],
  "type": "object",
  "title": "pause_strategyArguments"
}
```

</details>


## 同页回测入口（0.9.3）

首页保留左侧自选，右侧使用行情、回测、跟踪讨论三个页签，搜索独立放在顶部；搜索结果可直接选择收藏分组。分时、日线、周线、月线常显，其他周期和管理操作按需展开。设置在当前页弹窗打开。

固定的是“选择标的和策略 → 冻结数据与参数 → 检查数据 → 同一执行器扣费计算 → 比较收益/回撤/胜率/盈亏比/连续亏损 → 保存与复现”过程。样本池只是批量选择预设。首页回测默认适用性，可输入一只或多只已有快照的ETF并选择策略；研究验证模式另行展开。当前18只交易ETF可选，债券作为配置对照，未准备的数据明确拒绝，不能用别的标的替代。已有历史结果不会因换入口成为新样本。

HTTP/MCP任务请求可传 `codes: ["159516"]` 替代 `profile`，两者不能同时指定不同选择。管理器从当前核验快照生成不可变输入清单，再调用既有执行器；同数据、参数和策略重复运行复用结果。核心计算版本、候选封存和研究门槛不变。

验收：`test_selected_backtest.py` 核对代码选择、冻结身份、真实计算与分组原子保存；`unified_browser.py` 实际搜索分组、四周期、两次不同标的/策略回测、重复复用、导出、同页讨论与设置、电脑和手机布局。


`get_profile_research(code="holdings")`：读取个人适配扩展研究，code为representative、holdings或单ETF代码。返回紧凑指标、未通过项和年度选择；不返回全部原始账本，不改变策略启用状态。同源HTTP为`/api/research/profile`。
