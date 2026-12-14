# 通用助手运行时

版本 2.3 · 2026-12-14

微信、QQ是消息入口，观策是可调用的业务能力。助手的会话和任务由独立运行服务保存，原生Codex负责模型、工具和子智能体执行。渠道不直接拼接每次临时提示词来代替长期会话；每轮加载独立的用户profile与助手人设，以投资为主要协作方向，通用任务也正常处理。

本文记录本轮接口约定和已经取得的原生能力证据。软件验收、部署和手机送达分别核对，不以架构说明替代已运行结果。

## 边界与调用

```mermaid
flowchart LR
  W[微信] --> C[渠道适配]
  Q[QQ] --> C
  C --> S[独立会话与任务服务]
  M[观策监控任务] --> S
  S --> DB[(仓库私有SQLite)]
  S --> H[Harness契约]
  H --> N[原生Codex适配器]
  H --> F[Fake适配器\n合同测试]
  N --> E[原生App Server thread / turn]
  E --> T[模型、原生工具与子智能体]
  T --> G[观策MCP等明确配置的能力]
```

| 对象 | 负责什么 | 不代表什么 |
|---|---|---|
| 渠道适配器 | 收消息、身份配对、把消息送入指定会话、发送进展与结果 | 不是模型会话本身 |
| Session | 稳定的应用会话ID、provider、model、cwd、config、原生会话ID | 不是微信/QQ消息ID |
| Job | 用户请求、排队/运行/完成/失败/取消、持久事件、输出 | 不以HTTP请求持续连接决定存活 |
| Harness适配器 | 启动或恢复模型执行、流事件、取消、最终结果、用量 | 不拥有业务路由和渠道凭据 |
| Codex原生会话 | 原生上下文、压缩、工具调用及子智能体执行 | 不会自动接管当前桌面聊天的所有工具与插件 |
| 观策监控 | 提供带时间的数据、程序信号、专用研判任务及回执 | 不把未经验证策略启用或自动下单 |

同一个已配对用户可以从微信和QQ映射到同一通用Session，因此切换入口时继续原会话。自动盯盘使用独立投资Session，投资profile仅在该领域任务需要时加载；当前可以共用同一个私有工作目录。两个Session可以调用相同模型，但不得把监控提示词、投资profile和历史研判自动塞进普通问答。新建会话不自动灌入上一会话的近期对话；首次迁移旧渠道记录是单独、可核对的步骤。

## 独立服务接口

本机服务监听 `127.0.0.1:18882`，除基本存活探针外，使用本地Bearer token。token在仓库私有数据中，不写入URL、文档或Git。

| 接口 | 用途 |
|---|---|
| GET /health | 基本存活探针 |
| GET /status | 会话/任务计数、已注册provider和能力 |
| GET /sessions | 读取应用会话 |
| POST /sessions | 以key幂等创建会话；首次保存provider/model/cwd/config，已有会话保留原config |
| POST /sessions/update | 无在途任务时显式更新model/config |
| POST /jobs | 提交session_id、prompt、idempotency_key，可附output_schema/config；立即返回排队结果 |
| GET /jobs?id=… 或 session_id=… | 查询任务与结果 |
| POST /jobs/cancel | 以任务id请求取消 |
| GET /events?job_id=…&after=0 | 按持久序号增量读取事件，断开后继续 |

同一Session串行执行，避免两条输入同时改写同一个原生会话；不同Session可在服务并发额度内执行。新建相同key时，provider/model/cwd不同须报错；已有config原样保留，不因调用方更新了默认工具配置就隐式改变会话权限。需要变更时，在无在途任务的状态下通过sessions/update明确更新同provider的model/config。provider和cwd变化另建Session，不能将旧provider的原生会话ID交给新provider。任务的同一幂等键必须对应相同prompt/config/output_schema，变化须报错，不把不同请求复用成旧结果。

重启时，未完成运行任务标为interrupted，不自动重放可能已有副作用的prompt；已保存的native_session_id供下一条明确请求恢复会话。排队、运行、模型错误、取消和渠道发送状态是不同对象，最终答案完成不等于手机送达。

Windows原生执行器已补运行服务退出保护：先以CREATE_SUSPENDED创建Codex子进程，加入不可继承、KILL_ON_JOB_CLOSE的Job Object后才恢复执行。运行服务持有唯一Job句柄，进程退出或崩溃时由Windows清理本次原生进程及其后代，避免留下旧执行器后又恢复同一会话。分配失败即终止，不能先执行再降级绕过。真实受控验收已覆盖owner硬退出后子进程/孙进程均停止、分配失败时子进程尚未执行。

这项保护停止执行，不撤回已经完成的文件或外部操作。SQLite中interrupted状态也不等于业务副作用被回滚。Linux当前只验证正常取消时的进程组清理，没有相同的父进程SIGKILL保护，不能照搬Windows保证。

## 可替换Harness合同

适配器接口：

```text
RunRequest(prompt, cwd, model, native_session_id=None, config={}, output_schema=None)
adapter.run(request, on_event, cancel_event)
  -> RunResult(native_session_id, final_text, status, error, usage)
```

provider工厂由ProviderRegistry注册。服务按Session的provider创建适配器，通过同一事件/结果合同收取输出。Fake适配器用于验证服务合同，不伪装成第二个已接通的真实大模型。

Codex新会话使用原生`thread/start`，恢复时使用保存的精确ID执行`thread/resume`。旧CLI创建的原生ID已实际恢复验证。不使用`--last`挑选未知会话，不使用`--ephemeral`丢弃上下文，也不靠“最近12条聊天”替代原生会话。原生session事件一到达就持久化ID；中途进程退出不能把已创建的会话身份丢掉。

服务没有固定240秒结束任务的规则。长任务继续产生持久进展事件，用户可以查询或取消；是否有调用方明确设置的期限、原生工具期限、账号额度或模型错误，以实际配置和事件为准。取消通过cancel_event传入适配器，最终需记录确实停止后的状态，不能只把HTTP请求返回当作停止。

普通聊天不发送固定排队/处理中确认；模型过程事件不自动转发，用户可主动查询任务进度。QQ确认和最终回复使用不同msg_seq；超过被动回复窗口的结果走主动消息接口，平台仍可能按权限或额度拒绝。未知送达不自动重发，完整结果可通过`/result 任务ID 页码`读取。坏的控制命令或单条任务异常不会阻塞后面的停止/查询消息。

更换Harness不会删除应用保存的prompt、结果和事件，但不同Harness的原生上下文没有通用二进制格式。本轮不承诺把Codex内部历史直接交给另一套Harness无损续跑；需要显式新会话与上下文迁移，并保留旧结果。换模型、换消息平台和换Harness是三个不同动作。

## 原生能力实查

本机 `codex-cli 0.173.0-alpha.4.1` 的help明确提供`exec resume`、持久会话和`app-server`。官方App Server说明了thread/turn、流事件和恢复接口；生产适配器已改为原生App Server，使用thread/start或thread/resume、turn/start、turn/steer和turn/interrupt；CLI适配器保留作兼容实现与回归测试，没有失败后自动切换或重放。[官方App Server说明](https://developers.openai.com/codex/app-server/)

原生子智能体不是观策自己模拟的循环。本机已做一次真实隔离验证：显式请求仅创建一个子智能体，让其返回固定文字，父智能体等待结果后返回。核对原生会话的结构化记录，`collaboration.spawn_agent`和`wait_agent`均完成，并有`/root/native_child`的固定结果消息；最后输出`NATIVE_SUBAGENT_OK: NATIVE_CHILD_OK`。本次未修改全局配置、未复制模型认证、未增加第二次模型探测。

当时本机agents配置为max_depth=1、max_concurrent_threads_per_session=3、默认子模型gpt-6.1-sol。feature列表中multi_agent为deprecated/true、multi_agent_v2为stable/false；实际可调用结果优先于根据某个flag名字猜测。官方说明也要求以直接请求或适用项目/技能规则触发委派，子智能体会增加用量。[官方子智能体说明](https://developers.openai.com/codex/multi-agent/)

这次原生调用约26秒，父会话报告input 83,418，其中cached 55,296，output 78；这不是人民币费用估算或免费无限承诺。完整原始记录和账号元数据只留私有目录。

重要显示边界：本机`exec --json`的stdout只暴露了legacy wait事件，receiver IDs为空；完整spawn和子智能体回执在原生rollout中。可以说原生委派已验证，不能说当前适配器已经完整展示子智能体的所有生命周期。未来扩展展示须依据真实原生事件，不能自造执行进度。

独立Codex进程读取自己明确可用的原生配置、MCP、技能和权限。桌面应用中的插件、浏览器标签、登录状态和工具管道并不会因为复用了模型账号就全部继承。运行能力应由实际注册配置和调用证据说明，不能在微信里自称拥有当前桌面聊天的完整能力。

## 最少验收对象

以下是交付判据；通过状态须引用本轮实际测试记录，不以本表代替通过。

| 用例 | 操作 | 必须核对的结果 |
|---|---|---|
| 跨渠道续聊 | 微信发送随机记忆口令，QQ询问该口令 | 两条消息指向同一应用Session和native_session_id，回答正确；不能把口令重复写进第二条prompt来假装记忆 |
| 重启续聊 | 第一轮保存原生ID，停止并重启服务，再提交第二轮 | 原生resume使用同ID，旧prompt和结果仍可查询；running中断不自动重放 |
| 取消 | 提交一个持续输出进度的受控任务，再cancel | 适配器收到取消、执行实际停止、事件及最终状态为cancelled；后续同Session可继续 |
| 长任务 | 受控适配器运行跨过240秒，期间断开HTTP客户端 | 服务不因客户端断开或旧240秒常量结束；进度持续，可读取最终结果或取消。若只做加速合同测试，不称已完成真实四分钟运行 |
| 更换Harness合同 | 注册FakeAdapter运行同样的session/job流程 | 不修改业务/渠道代码即可收事件和结果；不向Fake传Codex原生ID，不称另一个真实模型已接通 |
| 通用/投资隔离 | 普通Session请求写代码或日常问答；监控Session读投资资料 | 普通请求不自动带投资profile/监控提示词；投资任务的数据及来源仍可查，两边状态不混写 |
| 原生子智能体 | 原生父智能体spawn一个固定结果子智能体并wait | 查真实spawn调用、子结果和父汇总，不能仅相信最终文本；本项已有上述一次实查证据 |
| 权限与工具 | 查询实际capabilities并调用一个明确注册能力 | 未提供的插件/浏览器明确不可用；审批或原生失败能读到，不伪装成功 |
| 消息送达 | 任务完成后在两个已绑定渠道投递 | 每渠道记录sent/rejected/send_unknown等真实回执；接口接收和手机确认分别记录 |

本轮已完成真实245秒墙钟HTTP验收：240.55秒时任务仍为running、已有52条持久事件；245.66秒完成并可读取完整结果。每次HTTP请求都已关闭后再轮询，工作没有依靠一条持续连接存活。使用的是受控FakeHarness，模型调用和外部消息均为0；该结果证明独立任务服务的长任务/持久事件路径，不冒称一次真实模型推理已运行四分钟。可复用`tests/agent_runtime_long_probe.py`，必须显式加`--run`才会执行，不纳入每次快速测试。

## 保存与迁移

源码在`assistant/agent_runtime/`，Session、Job和Event在`data/assistant/agent-runtime/runtime.sqlite`，具体私有路径归属沿`ASSISTANT_STORAGE.md`。聊天原件和已形成的策略材料仍保留在各自正式目录，不因更换模型重复生成或抹掉研究失败记录。原生Codex登录和会话存储由Codex管理，应用保存精确原生ID；项目不复制OAuth文件。

`gitignore`只是防止提交私有资料，不是备份。迁移机器需要应用私有数据、所用源码版本和相应原生会话资料，并重新核对账号及工具配置；只复制代码不能保证原生上下文可恢复。

## 私有配置和资料位置

`data/assistant/agent-runtime/settings.json`保存新会话默认provider、model和cwd，未配置时为codex、gpt-6.1-sol和data/assistant/workspace。更改默认值只影响新会话；既有会话须通过更新接口显式修改模型或配置。新增实际Harness时实现contracts并注册ProviderRegistry，通道及观策模块不需要改写。

`data/assistant/agent-runtime/runtime.sqlite`保存应用会话、完整请求/回答和已收到的原生事件；`channel-state.sqlite`保存微信/QQ共同选择的会话。原渠道inbox、conversation.sqlite、绑定和profile继续使用，未被清空。data全部gitignore。

为了直接复用原生登录和会话，Codex自身的认证及内部rollout仍由原生CODEX_HOME管理，不复制认证、不重定位全局目录。仓库保存可移植的请求/结果/事件及原生ID；另一套Harness不能直接读取Codex内部上下文，需明确的新会话迁移。默认原生workspace-write权限以当前会话cwd为工作区，其他目录开发应在对应项目创建会话；不会自动取得当前桌面聊天的全部权限。

启动仍用仓库start-assistant.ps1：先准备通用workspace，再启动独立runtime、微信、QQ及monitor。普通聊天不设置固定4分钟期限；时效性盯盘调用仍单独设240秒期限，避免过时研判占用行情任务租期。


## 日常使用增量（0.9.10）

当前生产provider仍为codex，底层使用CodexAppServerAdapter。运行中补充走原生turn/steer并绑定expectedTurnId；accepted才告知已交给当前任务，明确拒绝或当前没有active turn时排下一轮，unknown只保存不重放。steering表独立保存输入、附件及回执，不篡改初始任务请求的幂等身份。普通任务没有固定4分钟期限，盯盘时效期限仍保留。

微信发起的任务只在微信交付。在任务运行时从QQ发来的问题排入同一逻辑会话，由QQ单独收到该问题的答复。原渠道的中途补充仍可接入运行中的任务。新建会话只影响新输入，下载中的旧附件及先前收到的文字已冻结原会话。精确的“停止/停一下/停止当前任务”同时取消当前会话尚未提交的附件和文字；已经发生的工具动作不自动回滚。

微信/QQ图片和文件下载通过独立有界队列，下载不阻塞进度/停止/新会话控制。图片作为localImage输入原生模型，文件路径带不可信资料提示；内容在data/assistant/workspace/attachments，索引在data/assistant/attachments。GET中断可在重启后恢复，已落盘文件校验hash可复用，明确失败不无限重试。语音未接入。

personal MCP提供send_file/get_agent_tasks/get_conversation_history，观策仍为独立guance工具包。发送仅用户要求交付的工作区文件，固定绑定本人渠道；同一request_id绑定内容摘要/名称/类型/标题，未知最终发送不重试。微信和QQ的图片、文件四种真实发送已获用户手机正常打开确认；手机新发附件的入站→模型端到端仍待实际输入验证。

恢复监督器管理观策、runtime、微信、QQ和monitor，退出才有退避重启，不因模型慢或身份不确定强制重启。Windows当前用户登录入口直接pythonw，不修改执行策略；手动停止保留paused意图，登录不清除它。停止/取消登录启动入口见SUPERVISOR.md。


## 人设、个人资料与技能（0.9.11）

私有workspace/ASSISTANT_PROFILE.md定义助手风格，PROFILE.md定义用户偏好、主业和带日期事实。运行时读取这两份正文，通过原生thread的developerInstructions传入；不写进进程argv，旧会话续接也使用当前资料。公开仓库只保存默认模板和加载机制，prepare只在缺少人设时创建，不能覆盖用户自定义正文。人设不授予权限、不替代证据，当前用户要求优先。

agent-runtime/skills.json列出实际安装的技能入口；当前使用本机agent-collaboration-guide0.9.16，原生skills/list已确认enabled。普通聊天的turn/start附原生skill input，监控研判不强制附加技能步骤。无需复制维护源或local私有资料；跨电脑须安装相应技能并配置实际路径，缺失明确报错。

普通问答不再固定发“任务已接收”。程序事实和故障仍真实说明，不自动转发commentary、analysis/reasoning、无phase消息或工具原始数据；事件仍在本地保存。

### 归档会话恢复
收到继续对话的消息时，若thread/resume明确拒绝原绑定会话且原因为archived，适配器仅对该会话调用thread/unarchive，核对返回ID一致后重试resume一次；在此之前未启动模型轮次。其他错误、恢复失败或返回错误ID均停止，不创建空白替代会话，不自动重放已执行任务。测试覆盖恢复后仅启动一次turn及拒绝恢复反例。

### 正常收件静默
成功的运行中补充只记录steered和原始用户消息，不发送固定回执；最终答复只投递至发起任务的原聊天。附件等待不发送例行提示。明确失败、未知接收和用户主动查询状态仍反馈。测试检查补充进轮次、聊天零回执、重启不重复补充及最终答复到达；重新植入旧回执会失败。

### 对话表达（0.9.14）
渠道不再自动转发原生commentary或其他模型过程事件，最终正文和明确错误照常投递，用户仍可主动查询任务进度。原始事件留在本地记录中；盯盘通知不受影响。用户profile只作为按话题使用的背景，日常短句不触发自我介绍或资料复述。

### 每轮资料实际输入
已确认偏好除thread参数外，还作为turn/start的独立文本上下文传入，当前用户消息保持独立输入块。不能仅根据任务config或thread/resume回执判断资料已进入当前模型输入；验收需检查原生userMessage确实包含当前版本，且实际回复符合场景。私有资料通过RPC/stdin传输，不放进进程命令行。

### 侧栏与归档
微信QQ默认始终复用owner-default绑定的原生会话；只有用户显式新建话题才新建。原会话若归档，原生接口需要临时取消归档才能resume；本轮结束、取消或失败时恢复其归档状态，失败写事件，不换ID。测试副本必须归档收尾，不能留在用户侧栏。验收隔离记录留仓库data，不需要用户维护测试聊天。

### 助手默认属性
私有workspace/DEFAULTS.md保存用户助手实例的长期约定，与PROFILE.md、ASSISTANT_PROFILE.md每轮统一加载；不随业务工具和仓库重置。可用既有GUANCE_ASSISTANT_DATA_DIR选择同一数据根，搬迁应连同会话与历史迁移，不只复制人设。跨provider原生ID不可通用，需要适配导入或检索历史；目前仅Codex适配器完成，不宣称其他宿主已接入。技能私有偏好入口只保留唯一正文路由。

## 独立实例入口（0.10.0）

instance.py不导入观策；默认从LOCALAPPDATA/PersonalAgent/instance.json发现实例，可由PERSONAL_AGENT_INSTANCE指定另一个宿主入口。入口仅含稳定instance_id、私有data_root、runtime_url和代码位置，无凭据。资料/绑定/历史仍保存在用户选择的仓库私有根；不同仓库不新建资料。PERSONAL_AGENT_DATA_DIR为显式隔离测试或多实例覆盖，旧GUANCE_ASSISTANT_DATA_DIR兼容。

install_instance.py安装独立client与agent.cmd。client无需导入观策代码，读取同一个入口、使用私有根已有运行服务凭据。从任意目录调用agent.cmd，默认key=owner-default；--cwd只改变工作目录；--provider改变harness。未指定的属性沿当前会话，不重置成默认provider。/chat由运行服务统一加载实时profile/persona/defaults；客户端不必重复拼提示词，旧config不会覆盖现行属性。

已有认证本机HTTP提供POST /chat（prompt、key可选、provider/model/cwd可选）、GET /context、GET /history?session_id=...&after=...（完成任务分组兼容接口）和GET /transcript（公开对话事件）。外部宿主可以通过独立client或HTTP接入；不注入无关宿主的所有聊天。切换时自动传最近12个终态任务及已接收补充，最多60000字符，超量注明截断；完整原文仍保存并可分页检索。归档、历史与用户明确新会话按原机制。

RuntimeStore.bind事务保留逻辑ID/key；harness_bindings按provider保存原生ID，harness_changes留切换记录。在途/排队任务禁止切换。更换目录保留原provider原生会话；更换provider只用该provider自己的原生映射，不把其他provider ID传过去。切回时补传跨harness对话，避免只恢复过时native上下文。业务工具config独立可更换。

内置codex(App Server)与codex-cli两种harness。扩展在私有agent-runtime/harnesses.json声明provider到factory模块入口，格式 {"name":{"factory":"installed_package.adapter:Factory"}}；factory返回既有HarnessAdapter协议实现。通过注册与认证API接入后自动沿实例上下文，未安装插件明确失败，不静默换provider。模块由本机用户配置，不接受远程网页动态安装。

迁移必须迁移data_root完整私有资料并更新新宿主入口；平台凭据仍由各自原生认证管理。不声称远程机器或未接入的第三方平台能凭一份文档自动读取本机数据。

Codex CLI适配器也通过原生RPC检查已有会话，仅在明确归档拒绝时临时恢复，运行结束后恢复归档；不新建替代会话。预检不启动模型轮次。

## 自然对话配置（0.10.1）

独立实例私有agent-runtime/dialogue.json配置version=1、enabled、base_file、examples_file、eager_skills。文件路径相对data_root，限制在私有根内，缺失即明确报错；每轮重读，enabled=false回退原方式。仅作用于个人会话，不改变guance-monitor的独立研究执行。工具配置与事实正文保留，原生账号、沙箱与审批不变，不改全局Codex配置。

应用对话base通过model_instructions_file及App Server baseInstructions传入，续聊也明确刷新；正文不进进程命令行。eager_skills=false不逐句强制选择技能，真实技能入口仍提供给模型按任务读取，能力保留。工作区AGENTS只保留工作所需的入口与约定，普通聊天不用先加载工程流程。

GET /context返回同一变换后的instructions、skills和base_instructions正文，其他宿主可获得同样的角色示范与基础对话策略，不必依赖本机文件路径。/chat使用同一配置变换。模型选择仍由会话设置管理，可复用账号按任务调整，归档和原会话ID保留。

交互目标：适度主动，围绕用户真正关心的事情，不句句追问，不无关闲聊；受托任务持续做到实际结果，真实新结果/重要变化再反馈。话题切换不是默认取消工作。自然度由多轮与真实任务评估，不能拿文件存在、人物年龄答对或单条短回复冒充通过。

## 不打断任务的维护更新
更新使用restart-assistant.ps1：先让运行服务进入drain，阻止新任务开始、继续持久化新消息队列；等在途任务完成后才停止并替换服务，新服务继续处理队列。超时恢复调度并退出，不取消工作。stop-supervisor.ps1 -StopServices -Drain为同一机制；显式普通停止仍可取消任务，不用于日常部署更新。tests/test_agent_runtime_service.py验证在途不取消、新输入保留queued、恢复后只执行一次。

## 按需个人资料（0.10.2）

dialogue.json可设置profile_delivery=indexed。个人会话常驻人设、默认约定、用户profile的来源/版本、协作方向与章节索引；资金、风险数值和持仓原文不逐轮重复注入。资料并未删减，仍保存在唯一PROFILE.md；没有可识别章节的旧格式沿用全文，防止误丢用户资料。监控会话继续使用完整profile。

需要数据时调用个人MCP get_personal_context(document="profile",section="章节原名")，或认证HTTP GET /properties?document=profile&section=...。profile/persona/defaults是固定属性名，不接受文件路径；返回原文、文件位置、整个文件SHA256和选定章节。每次读取当前文件，更新不用重启。其他宿主从/context获取相同常驻内容，从/properties读取同一原文。

session_context_loader在运行服务中按会话选择资料范围，优先于客户端携带的旧提示快照，之后仍合并有来源的跨harness历史。工具配置、会话身份和完整历史不受范围选择影响。此机制不承诺模型绝不复述历史中的旧资料，原始长历史仍保留；自然度要看真实对话，不以context体积下降代替验收。

## 原生目标接续与阶段回报（0.10.3）

dialogue.json的continue_goals=true仅对codex App Server个人会话启用。适配器在原生turn结束后读取thread/goal/get：只有已经存在且active的原生目标才接续下一轮，沿用同一个job和native thread；无目标的聊天只执行一轮。paused、blocked、complete、usageLimited、budgetLimited均不继续，不根据回复中的“接下来”推测目标，不另加完成裁判。目标是否建立、更新或真正完成仍由原生模型工具和明确用户委托负责；持续目标不是默认无限闲聊。

每轮读取的goal状态和接续事件持久化到既有runtime.sqlite，GET /goals和get_agent_tasks可读取逻辑会话下最新观测状态。任务最终回复在目标停止后才由原渠道自动交付，中间final不逐条推送。重要阶段结果/必要问题可通过个人MCP send_update发给当前渠道的本人；复用原有通知账本、平台回执与历史，相同ID相同正文只发送一次，相同ID不同正文拒绝，未知发送不自动重试。普通确认和过程广播不使用此工具。

运行中显式/jobs/cancel或渠道/stop会中断当前turn，并把active原生目标按user来源暂停；服务退出只中断进程，不伪造用户暂停。重启不自动重放中断的操作。维护仍用drain等待在途工作完成。原生goal RPC失败明确报错，不靠新建会话、重置目标或静默退回单轮掩盖错误。

该执行能力目前在Codex App Server验证；CLI和外部harness不宣称拥有相同自动接续，CLI显式传continue_goals=true会报不支持。逻辑历史、属性和观测到的目标记录仍保留；接入别的harness需按其真实目标/任务接口实现能力映射。没有改造全局Codex宿主，也没有添加券商接口。

## 现行属性进入基础提示（0.10.4）

独立口令反证表明developerInstructions单独续聊刷新不可靠，但同一已归档原生会话的baseInstructions刷新匹配新随机值。应用配置了scoped base时，将现行角色/资料索引/示范并入基础提示，只在原生input中放实际用户消息、附件和显式选择的技能；不再为每轮伪造一条带完整应用资料的用户输入。新建与续接都传相同组合后的baseInstructions，不把私有正文放进argv。无scoped base的既有工具/监控路径保留原方式，避免未经验证地切换。

这不清除旧历史，也不能保证某句回复绝无AI味；基础提示传递、事实检索和实际多轮回复分别验证，不拿参数成功回执代替模型读到当前属性。

## 固定对话复测与记录复用

开发复测使用agent_runtime/dialogue_probe.py的checked_fork和NativeDialogueProbe，不以模型提到新事实来猜测fork边界。先读取原生thread，找到指定turn的前缀；fork后再读取副本，核对轮数、结束turn和user/agent消息内容一致，未通过就归档测试副本，不启动模型、不改原会话。该步骤已经用实际原生会话核验，源码单测保留“错误夹带未来轮次／改写内容／错误返回原会话ID”的反例。

NativeDialogueProbe接收调用方的RPC与harness工厂，在实例私有dialogue-research下保存冻结输入和结果。指纹包含原生历史、问题、模型、配置、应用base正文与执行代码；同路径base变更或输入变更产生新记录。相同冻结输入的完成、失败或运行结果不明均不自动重跑；有意增加一个采样才显式给新的sample_tag，不把它称为独立样本。占位和结果写入支持并发查重，未知回执保留，不因缺失结果发起第二次模型执行。结果不自动评选人设合格，也不能替代手机实收或动态行情的新鲜度验证。

只接受纯文本新输入，不接受可变图片或输出schema文件；原有工具能力不被此开发辅助改变。模型调用前测试副本已归档，适配器按既有机制临时恢复／恢复归档；结束时补核对归档回执，未知清理单独记录。调用方负责提供真实当前的有效配置和受控工作目录，普通聊天入口不自动运行这套复测。

来源会话的空闲范围由调用方持有：通过idle_guard提供运行服务drain／确认来源无在途工作／恢复原调度的上下文；forkable_source只在该范围内临时恢复归档来源，并在finally恢复来源归档。有在途工作就暂缓，不取消任务；没有guard时拒绝悄悄取消来源归档。ensure_archived读取原生持久路径核实归档状态，避免已归档再次调用archive报no rollout found而中断清理。该前置失败留记录，不能冒充已经生成了新模型回复。

## 静默同步本人纠正（0.10.7）

长期资料仍由独立实例的DEFAULTS/PROFILE/ASSISTANT_PROFILE单一正文每轮加载。另一个入口里用户对表达方式的明确纠正，也可作为有来源的原话同步到当前逻辑会话，避免只有人物资料更新、当下话头仍停在旧自我介绍。

独立客户端支持 `--context-file 原话文件 --source 来源 --request-id 稳定标识`，可选现有 `--key`。先按用户明确要求更新相应唯一属性文件并核验，再同步真实纠正；不把普通工程讨论、虚构示范、测试暗号或推测的偏好转入正式会话。无须用户手动运行。命令从独立实例定位服务，不能与普通message/provider/model/cwd混用，不能新建会话。相同ID相同输入复用，变化的输入必须新ID。

通用运行接口 `/chat` 或 `/jobs` 接受 `context_only: true`，须有幂等标识且仅文本。沿既有排队、会话串行、停止与未知不重放规则。Codex App Server使用原生 `thread/inject_items` 追加一条带来源的本人原话，不启动模型turn，不生成确认回复或目标接续；原归档恢复。该能力通过 `append_context` 声明，其他harness未实现时明确失败，不假装完成，不退化为多发一轮模型回复。公开历史区分context/context_result与正常reply，跨后端交接保留标志和原话。此接口不修改属性正文，也不添加操作授权。

原生上下文压缩仅在隔离副本试验，正式会话未压缩或更换。现有正常消息必须仍有完整最终答复；仅明确的context_only操作可成功而没有助手正文。

## 明确启动 Goal（0.10.13）

微信、QQ或独立客户端发送 `/goal 具体目标`，适配器在同一原生会话先调用 thread/goal/set（origin=user）并核对 active，再开始 turn。既有目标原位恢复，仅更新状态，保留目标累计用量和预算；本次任务范围随本轮输入传入。没有目标才创建。失败不悄悄退回单轮聊天；context_only 不启动目标。普通聊天不会被关键词误判成持续目标。自然语言明确委托持续工作时，模型仍可使用原生 create_goal。

沿用实例的轮次、时间、用量上限和证据账本，阶段只留历史；达到运行上限保留未完成目标，不自动换标识续费。显式停止仍暂停目标。此入口复用现有持续执行器，不另建会话或调度循环。

## 自然换话题（0.10.6）

微信/QQ里说“换个话题”是普通聊天，沿当前逻辑会话和原生历史交给模型，不再等同新建会话。只有明确的 `/new` 或“新建会话”才切换；停止任务的命令不变。由真实双渠道收件箱、HTTP与持久化会话测试验证，模型替身只用于检查路由，不能用其答复证明角色口吻自然。

## 完整公开历史与中途补充（0.10.5）

GET /transcript?session_id=...&after=...以既有events的追加ID作cursor，覆盖原请求、补充回执、最终答复、停止与中断结果，不导出分析/工具过程。query是原文字串搜索，limit为1至100；latest=1返回最近一页，before=before_cursor向前翻页，job_id可取指定任务。尚无回执的补充单列unconfirmed_supplements，accepted=null；拒绝/未知不能当已传入模型，也不自动重放。请求先入历史、晚些完成时结果用新事件入历史，避免游标跳过运行任务之后的答复。GET /history兼容原完成任务分组，增加supplements及历史图片路径；client的--history兼容，--transcript读取完整公开事件。

跨harness交接现在包含已确认接收的steering原文，失败/取消/中断保留状态说明。大任务截断优先保留最新补充，明确标记省略并提供job_id查原文，不只截取旧请求前半段。历史图片只提示数量与原文查询，不作为当前RunRequest.images自动附上。

通用个人MCP get_conversation_history独立于etfmonitor与mcp_tools，检索当前逻辑会话所有入口；早期渠道记录保留在shared_history，以include_legacy显式查询或无匹配的首次搜索回查，标明未核定逻辑会话归属。翻到会话开头或查询某job失败时不悄悄填入其他渠道历史。运行服务失败会标记partial/runtime_error，不冒充完整结果。

工具服务可声明logical_session_arg（个人MCP使用--session-id）。RuntimeService在每次执行前将当前逻辑ID绑定到该参数，替换旧ID且不改保存的配置；未声明的工具不变。该机制属于通用工具配置，不依赖Codex模型或观策。MCP跟随当前任务而非全局active选择，子agent继承相同工具上下文；其他harness照既有tools配置映射即可。runtime_client的地址从独立实例定位中读取，支持更换服务端口；会话ID不是凭据，profile正文仍不进argv。

应用层补齐旧版自带个人工具的会话参数；没有指定tool_servers的新客户端使用通用个人工具默认包。显式空工具集、第三方自定义工具集和独立盯盘通道保持原配置。GET /context默认跟随与/chat相同的active选择，导出session_id和已绑定的个人工具参数；指定key可读取另一会话的配置，不创建或切换会话。

## Goal累计额度与开发端交付

同一原生目标按createdAt保存额度，跨请求/重启从真实job用量累计；再次提交或更改普通请求配置不补充额度。到限保留yielded和原目标，新请求在模型启动前拦下。累计额度未知时不自动重跑。首次升级导入目标已有运行记录。明确新增额度目前需开发端核实授权后修改该目标额度，普通聊天不能隐式充值。

开发端代发的本人任务可显式配置result_channels=[qq,weixin]，终态由现有持久化outbox投递原绑定本人聊天，未知回执不重发。渠道原生收件仍沿原inbox订阅交付，不能同时配置两条交付路径。

## 日常交互修复（0.10.14）
旧目标到限时普通对话仍可单轮回复，本轮不自动接续旧目标；明确继续已耗尽目标使用/goal，追加额度由可信控制面记录，模型不能自行充值。累计归属按原生目标及任务绑定核对，其他目标不混计。运行中的/goal在同一会话排队，普通补充仍走原生steer。任务进度可查到限结果与实际用量。通知由独立线程投递，平台慢响应不会占用模型任务工作线程；发送异常由status.delivery_error公开。
