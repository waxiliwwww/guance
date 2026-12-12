# 安装通用助手

版本：1 · 2026-12-12

Windows安装Python 3.13、Node.js及npm、Codex，并先完成本机Codex登录。模型账号由原生Codex管理，不把登录凭据存进仓库。拉取后在PowerShell运行：

```powershell
./setup-assistant.ps1
```

脚本安装requirements-assistant.txt、requirements-market.txt、requirements-research.txt及assistant/package-lock.json锁定的Node依赖，准备实例后启动监督器。只准备不启动用 `./setup-assistant.ps1 -NoStart`。新机器的微信/QQ仍需本人绑定；Git拉取不包含个人profile、历史、绑定或token。已有实例由PersonalAgent/instance.json定位，默认继续原数据根，不隐式搬家。

assistant/defaults和workspace/ASSISTANT_PROFILE.example.md提供可提交默认模板：恋恋角色、自然交谈、默认同一会话、Goal有限执行及空白用户资料。首次准备复制到私有data_root，dialogue.json仅保存相对路径；模型默认gpt-6.2-sol，cwd按本机workspace生成。已有文件逐个保留，包括关闭对话的设置。个人历史须通过私有迁移包迁移，不能由模板重建。

运行 `python assistant/prepare_workspace.py` 也可补齐缺失文件；默认启动监督器和直接启动runtime均会准备。工具文件可刷新，私有属性和对话正文不会被覆盖。跨机器若迁移既有settings.json含旧cwd，须使用迁移工具重定位；本安装器不会擅自修改已有配置。

验证：干净临时目录分别装配两台机器，读回真实dialogue/context和本地cwd，再改私有正文并关闭dialogue、重复准备，检查自定义完整保留。该测试不调用模型、不绑定微信QQ；全新实体机器的模型登录/平台扫码须现场核验。

协作规约技能若缺失，setup尝试从唯一维护仓库waxiliwwww/agent-collaboration-guide安装至本机CODEX_HOME/skills；已有安装不覆盖。Git或网络不可用时保留空技能列表，聊天仍可用，并显示警告。技能后来补装后，可在私有agent-runtime/skills.json登记本机SKILL.md路径；不要复制旧机器绝对路径。
