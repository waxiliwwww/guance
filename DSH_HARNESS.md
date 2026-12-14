# DSH 原生 Harness 接入

2026-12-14 · v2 本机部署记录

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

DSH headless图片输入、静默context_only尚未映射，明确拒绝而不降级。运行中steer不支持，沿已有服务排下一轮。非 Goal 的普通对话仍走原单轮入口。输出schema由提示约束并本地jsonschema验证，非provider原生强制schema。

部署环境必须使用原项目.venv解释器（含mcp），系统Python没有mcp包会令MCP启动失败。dsh.cmd由安装host-command目录自动发现，监督器PATH无需修改。私有profile只取桌面现行provider插件配置，不输出密钥。

## 微信／QQ 原生 Goal

在原聊天发送 `/goal 任务`。进程复用相同 DSH Session、原生 Goal 对象和原生续轮驱动。等待 Goal 明确完成才把交付结果返回原消息；轮次答复仅留原生会话。到限、等待本人或停止时保存部分成果并明确尚未完成。收到“停止当前任务”时停止当前运行，目标仍可续接。下一次 `/goal resume` 沿用目标；修改目标用 `/goal edit 新目标`，沿用旧额度。

额度以逻辑会话和目标身份持久计量。迁移旧 Codex 目标时同一身份继续计费。对早期缺摘要的原生 Codex 作业，从明确的 turn/start 与用量事件补算；只读已完成 Goal 的普通聊天不计入，确证在启动前失败的调用按零模型轮处理。确实缺回执时冻结续跑，不把未知记为零。用量按实际模型回执计量，最后一个在途模型步骤可跨过用量阈值。

隔离原生验收实际跨两轮创建、读回并追加文件，原生标记 complete。真实渠道接收测试必须分别核对原始入站及手机回执；仅 HTTP 或受控收件夹具不能替代手机实收证明。
