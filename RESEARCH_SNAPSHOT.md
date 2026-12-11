# 研究快照更新入口 v1

`etfmonitor.research_snapshot` 只更新离线研究输入，不运行策略、不启用交易、不写全局 exposure ledger。旧快照不覆盖；完整更新成功后，在指定目录生成一个独立版本。网页、HTTP/MCP 和任务管理器可以接下面的同一入口。

```python
from etfmonitor.research_snapshot import update_snapshot

result = update_snapshot(
    "datasets/research_v2",
    "research_snapshots",
    dry_run=True,
)
```

`dry_run=True` 不写任何文件，原始来源与检查结果在返回值的 `evidence` 中。检查通过时状态为 `ready`；去掉 `dry_run` 才能另存新版本。CLI 与函数复用相同实现：

```powershell
python -m etfmonitor.research_snapshot --snapshot datasets/research_v2 --versions research_snapshots --dry-run
```

主要返回字段为 `status`、`source_manifest_sha256`、`completed_date_limit`、`target_cutoff`、`appended_by_code`、`issues`、`snapshot_path` 和 `evidence_path`。调用方必须按 `status` 判断；有证据文件不等于已经生成可运行快照。

|状态|含义|
|---|---|
|updated|完整新版本已发布，`snapshot_path` 指向新目录|
|ready|只读检查通过，可以另存；本次没有写新版本|
|staged|只检查了局部 `codes`，只能暂存，永不生成整池 manifest|
|no_completed_bars|整池检查没有新增已完成日期，没有新版本|
|needs_action_review|新/变化/遗漏的行动、无法核验的行动来源或异常价格跳变需要核验|
|source_unavailable|行情来源失败；旧快照保持可用|
|history_revision / history_gap|供应商改写/补入/遗漏旧历史，或近期窗口覆盖不到旧末日；须独立复核|
|invalid_data / incomplete_coverage|行情非法或有资产缺少新交易日报价且停牌未核验|

报价默认复用 `market.daily_bars(code, adjust="none", count=640)`。仅保留未复权 `day` 日线；日期、OHLC 和成交量完整校验。每次窗口必须覆盖旧末日，重叠历史的 OHLCV 不得被暗改。窗口不足时停止，不把数据截断当作完整补历史。当前默认入口是增量更新器，不是任意年份的全历史补数器。

上海时间 16:00 之前剔除当日 bar，只接受此前日期。16:00 之后才允许当前交易日供应商已收盘日线；这是保守的收盘时间检查，不保证供应商永不事后修订。周末、未来日期、复权字段、重复和乱序数据都拒绝。今日未完成 bar 的数值也不写入暂存报价文件，只记录被排除的日期。

完整新版本必须检查母本全部资产，包含全部交易腿和债券基准。任何资产缺新交易日数据都会阻止发布，除非母本已有经核验的 `verified_halts`。真实停牌资产保留原始日历，既不补造价格，也不删其他资产的日期。传 `codes` 只检查局部时，状态为 `staged`；即使其他检查成功，也不生成可运行整池快照。

公司行动默认从天天基金公开分红/折算网页发现。来源必须可识别且包含完整事件表或明确的无事件标记；失效或无法解析不会被当成“无新事件”。网页中的四舍五入比例仅用于识别旧事件，旧快照已核实的精确比例、取整规则、分红和原始行动文件一律保留。新事件即使带自报 `verified` 标记，也必须返回 `needs_action_review`，原始网页/结构化证据留存于暂存目录的 `evidence/updates/.../sources.json`。

这不是公告自动审核器，也不承诺公开网页覆盖一切未披露事件。发现新行动后，需另行核对基金/交易所原件、精确比例、取整和时间，再将经审核动作纳入新的正式母本；更新器不会从价格跳变猜测拆分比例，也不自动核准新动作。个股默认缺少相应行动发现器，因此需要注入可核验来源，否则不能发布新快照。

成功版本原字节复制母本冻结的 PDF、runtime 与行动文件，新增原始日线后重算整个新版本的 manifest hashes。忽略未冻结缓存，不纳入 `__pycache__`。继承每资产 `exposure`、`legacy_exposures` 和样本分类，保留父 manifest hash；改目录、下载新数据或创建版本都不会清空历史暴露，也不会自动宣称新的 OOS。确认资格仍由既有全局样本协议判断。

可注入 `provider(code, adjust="none", count=640)` 和 `action_provider(code, asset=..., now=...)` 测试数据边界。后者返回 `complete/source/content/dividends/splits`，其自报审核字段不能绕过新行动审核。

验证命令：`python -m unittest tests.test_research_snapshot -v`。覆盖完整另存、原字节复制、exposure 保留、盘中过滤、断源、重复、历史改写/补入、精确行动保留、新拆分/分红、行动来源失败、局部暂存、全池日期不齐与真实停牌日历。

2026-12-11 12:45 CST 的真实只读抽查仅请求 511010：已完成日期上限和供应商最后已完成报价均为 2026-12-10，新增 0 行；公司行动网页正常识别，未发现与已核实动作不一致的事件。此次只读抽查没有写快照、dataset 或全局 ledger，也不代表全部资产已通过实时更新检查。

2026-12-11 13:16 CST 完整 19 资产在线只读复查：所有行情及行动来源检查完成，status=no_completed_bars，截止 2026-12-10，各资产新增 0 行，issues 为空。未生成新版本；这验证了当前无新增数据时的整池路径，不等于已验证未来真实新增交易日或新公司行动。
