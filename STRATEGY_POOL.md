# 机器验证策略池 0.1.0

研究页 `/research` 的“机器验证策略池”折叠区可导入、查看、导出机器研究记录。首页不增加常驻入口。原有“比较两种方案”仍属探索回测，原订阅行为保持不变，不代表通过策略池资格。

导入只保存证据。服务端校验格式、参数哈希，按固定口径重算资格算术；不会重跑导入方的回测，也不会读取本机证据路径、执行上传代码或把AI点评变成信号。源码哈希、数据哈希和证据文件哈希仍是导入方声明，`provenance_status=imported_unverified`。当前执行器注册表为空，全部导入记录 `activatable=false`，`signals=null`、`signal_status=not_evaluated` 表示尚未运行信号判断。

## 固定资格口径

服务端 `holdout-six-gates-1` 随每条记录持久化口径与哈希，忽略导入字段自报的 passed/qualified。A、B 分别计算六项；任一失败、缺数据/证据或B未评估，历史资格均受阻：

1. 基础成本净收益 > 0。
2. 压力成本净收益 > 0。
3. 压力成本利润因子 > 1。
4. 压力成本盈利标的数 > 标的总数的一半。
5. 压力成本盈利年份数 > 可评估年份数的一半。
6. 压力成本自然完成交易 >= 30；强制平仓不计入此数。

年度可评估标记、指标与证据由验证程序提供，服务端不推断缺失值。各门槛缺证据出处或SHA-256时为 unknown，不伪装成未触发。利润因子在提供原始 gross_profit/gross_loss（均为非负金额）时重新相除；正盈利、零亏损且有自然交易时标为正无穷。单独声称 profit_factor_infinite=true 不会通过，零交易或全平交易没有利润因子。胜率、盈亏比、收益回撤和最长连亏是历史统计，缺失值保留 null。

`historical_qualification=passed` 只表示导入数据通过两段门槛算术，仍不等于已验证来源或可执行。将来启用须接入经审查的本地固定执行器，按规则版本、源码哈希和参数哈希绑定，研究与前向信号共用计算函数；不能让导入操作填充执行器注册表。

## 记录格式

HTTP POST `/api/research/pool/import` 接收 `{"record": RECORD}`（沿用本机会话token，整个请求 <= 16KB）。网页可导入原始RECORD或本页导出的完整审计包。下面是结构示例，无实际回测含义；哈希须替换为真实值，参数哈希为排序键JSON的SHA-256（同 `strategy_pool.digest`）：

```json
{
  "schema": "strategy-pool-record-1",
  "title": "规则名称 / 评估批次",
  "rule": {
    "id": "fixed-rule-id",
    "version": "frozen-version",
    "sha256": "源码SHA-256，64位小写十六进制",
    "parameters": {},
    "parameters_sha256": "参数JSON的SHA-256"
  },
  "producer": {"name": "机器验证程序", "version": "程序版本"},
  "protocol_sha256": "冻结研究协议SHA-256",
  "stages": {
    "A": {
      "sample": {
        "start": "2021-01-01", "end": "2025-12-31",
        "codes": ["159516"], "data_sha256": "样本数据SHA-256"
      },
      "scenarios": {
        "base": {"net_return": null},
        "stress": {
          "net_return": null, "cagr": null, "max_drawdown": null,
          "win_rate": null, "payoff": null, "profit_factor": null,
          "gross_profit": null, "gross_loss": null,
          "trades_count": null, "max_consecutive_losses": null,
          "positive_instruments": null, "instruments": 1
        }
      },
      "folds": [{"year": 2021, "eligible": true, "stress_net_return": null}],
      "evidence": {
        "base_return": {"source": "验证结果文件#具体位置", "sha256": "证据文件SHA-256"}
      }
    },
    "B": null
  }
}
```

两种成本均可提供完整指标集。门槛证据键为 `base_return`、`stress_return`、`stress_profit_factor`、`positive_instruments`、`positive_folds`、`natural_trades`；每项均需 source 与 sha256。B未评估保留null，不复制A结果填充。小数比率用于收益、回撤和胜率；最大回撤为[-1,0]；payoff为平均盈利/平均亏损，profit_factor为总盈利/总亏损。`trades_count`只记自然完成交易。

## 同源接口与持久化

| HTTP | MCP | 结果 |
| --- | --- | --- |
| GET `/api/research/pool` | `get_strategy_pool()` | 口径、能力、所有记录 |
| GET `/api/research/pool?id=内容哈希` | `get_strategy_pool(record_id)` | 原记录、保存口径、A/B六项结果、阻碍原因 |
| POST `/api/research/pool/import` | `import_strategy_pool_record(record)` | 不可变记录及服务端资格结果 |
| POST `/api/research/pool/activate`，`{"record_id":"内容哈希"}` | `activate_pool_strategy(record_id)` | 当前明确拒绝，无执行适配器 |

共享链路是HTTP/MCP → Research.pool → StrategyPool → Store。SQLite新增strategy_pool表；记录ID是原RECORD内容哈希，相同记录重复导入返回首次保存内容和时间。无覆盖/删除接口；原研究、订阅、提醒和数据表内容不变。新数据库表只有应用使用该数据库时才创建，源码改动不代表生产实例已部署。

验证：`python -m unittest discover -s tests -p test_strategy_pool.py -v`；浏览器：`python tests/pool_browser.py`。均仅用隔离临时SQLite、合成记录、随机端口和静默通知器，浏览器为独立无头会话；不取生产数据、不发送微信、不读取未启封的B段结果。

真实A段接入验收：`python tests/pool_real_record.py --research-dir <冻结研究目录> --strategy rsi14_rebound --output data/pool-real-verification`。该脚本固定只读stage_A.json、protocol及冻结清单，核验源码与A标的输入文件哈希；sample.data_sha256是A输入文件及公司行动哈希映射的规范JSON摘要，并保留input_hashes原映射。通过隔离HTTP导入和读回，与原A六项check逐项比较，B固定null，检查启用拒绝、原订阅和事件不变、研究原件哈希不变。脚本不执行研究代码、不访问B段结果，也不是生产执行适配器。
