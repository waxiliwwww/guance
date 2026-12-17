# 助手代码与私有资料

版本 1.1 · 2026-12-11

本机指运行观策的电脑。项目资料以本仓库为归属，不依赖某次 Codex 会话临时目录。

| 路径 | 内容 | Git |
|---|---|---|
| assistant/ | 微信/QQ适配、共同模型调用、工作区模板、依赖锁 | 提交 |
| data/assistant/workspace/PROFILE.md | 投资偏好的项目正文 | 忽略 |
| data/assistant/workspace/strategy-ideas/ | 明确保留的策略设想，未验证，不自动执行 | 忽略 |
| data/assistant/workspace/reviews/ | 明确保留的复盘材料 | 忽略 |
| data/assistant/conversation.sqlite | 跨渠道对话，独立于模型 | 忽略 |
| data/assistant/text-state/、qq-state/ | 原始消息、发送回执、日志、QQ配置 | 忽略 |
| data/assistant/state/ | 微信绑定及既有接入状态 | 忽略 |
| data/research-ledger/ | 本机唯一研究样本暴露账本 | 忽略 |
| data/profile_research/、independent_research/ | 已有研究结果，沿用既有目录 | 忽略 |
| etfmonitor/、research_requests/ | 固定策略执行程序和研究请求定义 | 提交 |
| datasets/ | 用户已授权保存的历史行情快照 | 提交 |

没有把所有聊天自动编成策略。策略想法先留对话；明确整理时写入 strategy-ideas，经过固定验证后才形成代码和研究结果，是否执行另行决定。相应目录首次创建不代表已有策略材料。

## 启动

使用仓库 `.venv` 安装 `requirements-assistant.txt`；在 `assistant/` 运行 `pnpm install --frozen-lockfile --ignore-scripts` 安装官方QQ扫码SDK。已有模型登录由原生Codex读取，不把OAuth复制进项目。

仓库根目录运行 `./start-assistant.ps1` 同时启动微信、QQ和主动监控worker，或用 `-Channel qq`、`-Channel weixin` 只启动指定聊天通道。观策后台也须运行。扫码页为 http://127.0.0.1:18879/ 。已绑定无需重扫；仅首次配对文字用于绑定本人QQ身份。主动监控频率、状态与边界见PROACTIVE_MONITOR.md。

工作区工具由 prepare_workspace 刷新，PROFILE和私人笔记不覆盖。微信和QQ成功回复后写同一个conversation.sqlite，每次带入最近6轮；旧记录可通过get_chat_history检索。MCP共用观策查询、讨论、跟踪、主图标注和固定研究任务工具；聊天中可保存策略设想/复盘，但不会自动注册或启用策略。此目录不等于数据备份：换机器需安全迁移整个data及相应源码版本，并重新验证模型登录。

主动通知投递账本在data/assistant/monitor-state/delivery.sqlite；任务、结果和主图事件存在原观策数据库。原生模型每次运行在data/assistant/model-runs保留独立日志/正文；包含个人对话，不能提交Git。发送前持久化；崩溃时不确定的投递记send_unknown，不自动重复发。QQ主动消息使用官方主动接口，不借用户消息ID规避限制；微信依赖有效会话上下文，平台拒绝和未知送达明确展示。

2026-12-11实际验收：原生模型调用工具，后台test任务完成、看板读回，微信/QQ接口成功且用户确认两边手机均收到。仅证明这次链路；完整交易日、长期平台额度和独立新闻采集没有借此宣称完成。

研究账本必须全机唯一，换工作树或输出目录不得产生空账本。此机原 LOCALAPPDATA/Guance/research 入口用目录联接指向仓库 data/research-ledger；这是同一文件的兼容入口，不是第二份账本。迁移时检查全部表和冻结记录，禁止重新运行研究掩盖丢失。

通用账号登录和系统包缓存仍由各自软件管理；项目不接管Codex账号文件。凭据/聊天/个人profile只进data，禁止通过git add -f加入仓库。

## 2026-12-17 · v0.11.33 通用规则和个人资料

通用行为随 assistant/instance.py 更新，普通对话、监控和旧身份入口共用。assistant/defaults 与 assistant/workspace/ASSISTANT_PROFILE.example.md 仅供首次填空。个人称呼、风险承受能力、持仓及研究结论都留在实例内。仓库更新不重写已存在的个人文件。

新安装运行 `./setup-assistant.ps1 -NoStart`，默认预留 `data/assistant/workspace/`。有实例时先按 PERSONAL_AGENT_INSTANCE 或本机 PersonalAgent/instance.json 的 data_root 定位。PROFILE.md 存本人资料，ASSISTANT_PROFILE.md 存角色，DEFAULTS.md 存个人约定。常用偏好写进 PROFILE.md 的“助手的主要协作方向”，其余章节按需读取。strategy-ideas 和 reviews 留作个人研究与复盘。

Git 只同步通用部分。发布源码用 git archive，不直接打包工作目录。个人资料换机走 [私有迁移](PRIVATE_MIGRATION.md)，迁移包单独保管。忽略规则无法保护强制添加、已跟踪文件或手动压缩包。
