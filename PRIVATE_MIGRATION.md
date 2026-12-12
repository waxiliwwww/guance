# 换机器保留个人助手

版本1 · 2026-12-12

仓库保存代码、默认角色和安装流程。你的资料、会话及研究证据保持在忽略的私有目录；Git clone本身不会恢复这些内容。

## 原机器导出

先停止服务，避免跨数据库导出时仍有消息写入：

```powershell
.\stop-supervisor.ps1 -StopServices -Drain
.\.venv\Scripts\python.exe -X utf8 assistant/private_instance_migration.py export --root .\data\assistant --repo . --out .\data\exports\private-instance.zip
.\start-supervisor.ps1 -NoBrowser
```

包是未加密的私人备份，可能包含聊天里填写的敏感信息；只通过自己的可信介质转移，不提交Git、不上传公开网盘。重复导出须使用新文件名，不覆盖旧包。

## 新机器恢复

先拉取仓库，先导入私有包，再初始化默认实例。尚未创建venv时可用已安装Python执行导入（只用标准库）：

```powershell
python assistant/private_instance_migration.py import --archive D:\你的备份\private-instance.zip --repo . --locator "$env:LOCALAPPDATA/PersonalAgent/instance.json"
.\setup-assistant.ps1
```

导入遇到既有实例、数据账本或定位文件会拒绝覆盖，不会替你删旧数据。默认安装也不会覆盖已恢复的人设和资料。

恢复的是同一逻辑会话、公开历史、个人资料、额度和研究样本记录；旧原生Codex会话文件不在包里，新机器使用新原生会话并交接旧公开历史。Codex重新登录，微信／QQ重新扫码绑定。技能缺失和研究快照缺失需按导入报告处理，不能当作已恢复。

包不包含完整行情研究快照和外层独立研究报告目录。完整搬迁观策时还需单独带走repo/data/research_jobs、independent_research等私有研究数据；不能把这个个人助手包当作全站备份。已经测试过的成功、失败及未知证据保留，不能因为新机器就重跑。
