# DSH 原生 Harness 接入

2026-12-14 本机部署记录

生产个人会话与独立 guance-monitor 已改用 dsh / gpt-6.1-sol。模型提供方复用本机 DSH 桌面现行 runtoken（dsh-llm-pi-ai），不调用 Codex 模型。原 provider 注册保留用于旧历史识别，不作失败自动回退。

## 实际入口

渠道仍进入认证本机运行服务 http://127.0.0.1:18882，原 owner-default 逻辑ID不变。私有 agent-runtime/harnesses.json 注册 agent_runtime.dsh:DshAdapter，settings.json 选择 dsh/gpt-6.1-sol。当前GUI与DSH微信插件会话选择不变。

适配器调用已安装 dsh.cmd 的显式 guance-headless profile，使用原生 --json 与 --session-id。DSH负责模型、工具循环、压缩与持久会话；不是单次HTTP聊天。stdin只承载当轮消息，现行资料及基础提示通过每轮临时overlay传递，不进argv。旧provider原生ID保留在原映射，跨provider使用应用既有历史handover及当前会话history工具。

MCP按原工具服务器配置装载；dsh_mcp_filter.py同时过滤tools/list和tools/call，保持原allowlist，不扩大其他工具权限。个人工具携带既有逻辑session参数。独立profile不装微信QQ轮询插件，防止重复收消息。

## 已验证

- 原生隔离会话首轮返回DSH_NATIVE_OK；第二轮精确同DSH ID，实际read工具完成，正确回忆口令。
- 生产原owner-default逻辑ID保持 b25673abe6094dcfa84e59bfb80d9d8c。
- 生产原生会话 session-ecd6bacb-32ab-4edc-a5eb-4e76e36d0794 两轮一致。
- 生产job 678e24b352724257934ce027677605ad实际history工具完成；发现旧个人allowlist缺当前资料工具后明确报未完整通过，未重放相同请求。
- 更新为项目已有完整个人工具包后，job cb835a3423604817aeba0b0c8a93473e 精确续接，真实get_personal_context与guance get_watchlist的call/result完成，final DSH_OWNER_READY。第二轮未重复口令。
- tests/test_dsh_harness.py 三项合同测试通过。
- 维护先认证drain，检查目标session无在途任务，未取消用户任务。监督器继续管理原运行入口。

私有原始证据在data/assistant/agent-runtime/dsh-production-resume-evidence.private.json，不提交资料和凭据。

## 明确边界

本轮证明认证HTTP进入原QQ/微信共用逻辑会话后的真实模型与工具回复，不等于手机实收。QQ微信绑定、历史、资料、监控设置与代码未清空；监控模型入口已切DSH，未制造行情任务验证研判。

DSH headless图片输入、静默context_only尚未映射，明确拒绝而不降级。运行中steer不支持，沿已有服务排下一轮。原生DSH目标/子智能体工具随profile存在，但应用层Codex goal累计预算、明确/goal与取消目标语义未完成等价映射，不能宣称全部兼容；本轮未再调用子模型验证。输出schema由提示约束并本地jsonschema验证，非provider原生强制schema。

部署环境必须使用原项目.venv解释器（含mcp），系统Python没有mcp包会令MCP启动失败。dsh.cmd由安装host-command目录自动发现，监督器PATH无需修改。私有profile只取桌面现行provider插件配置，不输出密钥。
