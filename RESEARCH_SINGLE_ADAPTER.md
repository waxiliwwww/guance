# 24套单ETF规则适配 0.1.0

`research_single_adapter.py` 为统一研究工作流提供单ETF计算入口，不提供监控启用、券商下单或上传代码执行。原股债5规则与3对照继续由原适配器计算；新增24规则与buy_hold对照由本适配器计算，总目录为29规则、4对照。

## 主流程接口

- `SINGLE_RULES`：冻结16规则及扩展8规则标识。
- `SINGLE_CONTROLS=('buy_hold',)`：同一原账本的买入持有对照。
- `install_runtime(snapshot_root)`：从发行包复制固定原字节到快照runtime/single/，返回须合并到manifest.files的7项SHA-256映射。已存在不同内容则拒绝覆盖。
- `validate_runtime(snapshot_root, manifest)`：验证7个源码/协议文件已登记且字节匹配固定注册哈希，并核对实际NumPy/Pandas版本。
- `dependency_versions()`：返回实际依赖版本，供plan.execution_identity冻结。
- `compute(snapshot_root, plan, cell)`：返回与原工作流同形的`{plan_id, cell, result}`。

输入沿用同一snapshot：manifest.assets[code].file指向含series.raw的原始日线，manifest.actions指向按代码分组的splits/dividends，manifest.bond指定完整主日历来源。每次读取均复查manifest.files哈希；每cell使用plan.capital_per_pair、cell.stress和cell.window，不覆盖冻结佣金/滑点/策略参数。主流程仍负责冻结完整计划、年度格子、样本使用记录及任务状态。

## 保留原金融程序

发行目录`etfmonitor/research_single_runtime/`中的以下文件来自已经审核的expanded_pool，逐字节保存。Git目录内.gitattributes禁用文本换行转换；复制/压缩也必须按二进制复制，否则校验会失败。

| 文件 | SHA-256 |
| --- | --- |
| backtest.py | 1ee73e9e77acdbc660475e83d322d0fbf53e738c4ad9c62f1e94e2bdf6265301 |
| rules.py | f32127a7b5fbd80111ae8530c1f39fd5d23ff4a8c8e6582bf470071a4a3c599c |
| extensions.py | 27e2f6fbc7cfa974f6771c2a3c83ace3ab44f70042815bb334126f80e7d5d825 |
| protocol.json | faf76fcadc23345bd09b5c0539309f8428ddebfb855dd0dc178e6e0cd92c80c4 |
| extension-protocol.json | 9d6e6e75e49557cd44249fab5ce7d7941948326980988a52bed00d2a9fae893f |
| vendor/etfmonitor/strategy.py | 89f366b609197095dcf22ec45bce3871ec47d1db2cb096d34f84908a464acb7d |
| vendor/etfmonitor/rules.py | 982fd128a671a73d3705ca16c3d427b354d0bc9785c070e152b5dc4dfaad3629 |

加载时使用私有module图及局部导入解析。原backtest的sys.path修改只作用于副本，其original.analyze替换只作用于冻结vendor副本；不会替换sys.modules中的backtest/rules/extensions，也不会修改当前应用etfmonitor.strategy。原bt.load使用的data与公司行动文件从同一快照经过哈希检查后在临时目录物化；原加载、复权、指标、规则及账本函数原样执行。临时目录结束即清理；不读取研究源目录的未登记数据或vendor依赖。

固定依赖（从现有ETFMonitor研究venv实测）：`numpy==2.5.5`、`pandas==3.1.2`。独立包requirements必须列出这两个版本；版本不同即拒绝计算，不能静默套用另一版数值行为。Python版本也应由主计划保留。安装命令：`python -m pip install numpy==2.5.5 pandas==3.1.2`。

## 日历、样本与输出边界

原单ETF账本的指标与每5日规则按原始实际报价序列计数；适配器不插入新报价改变其索引。输出对齐完整主日历：上市/200条预热之前保留该cell现金份额；显式verified_halts内的停牌日延续前日估值并标注。未知缺失日线、缺公司行动、原始价异常、主日历漏日均报错，不解释成没有信号。

原单ETF内核不支持同生效区间发生拆并与现金分红，故在任何指标/账本计算前拒绝。`validate_actions(raw, action, code)`可供共享数据质量阶段调用；它严格按原加载器的相邻报价区间合并事件：拆并previous_date<=event_date<current_date，分红previous_date<ex_date<=current_date。不同自然事件日期但落入同一停牌后恢复区间也会拒绝，不能悄悄改冻结公式。单独拆并、单独分红及不同生效区间仍沿原逻辑。

原冻结simulate要求区间内索引i>=200的可计算日线至少30条：0条时为cash_only_warmup，整段保留现金；1..29条明确报错，主流程数据质量预检应一次列出不足的格子，要求调整计分区间。不能删除样本、补未来数据或把这类未计算格子当成现金收益。首版真实profile默认从2024-01-01计分，可避开旧上市首年的该限制；最终仍须按实际数据预检。

result保留原equity、order_log及费用；trades仅含自然完成周期并加asset='stock'。终末forced估值单独存terminal_valuations，不计自然交易数/胜率/PF；其账面价值和原估计退出费用仍保留在NAV。terminal_provision是原closing_cost_provision的同义字段；gross_profit/gross_loss与gross_profits/gross_losses同时提供给共享汇总。signal_log为空且signal_log_available=false，原账本没有明确保存的信号不会伪造出来。

## 验证

`python -m unittest discover -s tests -p test_research_single_adapter.py -v` 覆盖24规则各一次、年度/资金/成本、自然周期与终末估值分离、现金前缀、停牌/未知缺数、源哈希及依赖版本、应用导入状态不变。

实际原账本逐单比较需设GUANCE_FROZEN_SINGLE_SOURCE为原expanded_pool目录；可另设GUANCE_ALLOCATION_SOURCE为allocation_pool目录、GUANCE_REFERENCE_SNAPSHOT为已核实停牌清单所在snapshot目录。用同一命令运行，测试在独立子进程执行原程序，与新入口比较真实512690/rsi14_rebound的每笔订单、自然周期、实际观察日净值及费用收益回撤，另检查完整主日历。未设置源目录时只有该现场比较被明确跳过，不冒充已经验证。
