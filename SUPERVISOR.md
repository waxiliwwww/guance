# 本机后台恢复与登录启动

2026-12-11 · v1.0

`assistant/supervisor.py`负责本仓库五个进程：观策18765、通用运行服务18882、微信18877、QQ18878、主动监控18880。18883仅为监督器单例锁。程序代码在仓库，状态、进程输出和恢复日志统一在`data/assistant/supervisor/`，不入Git。

默认每轮检查后等待5秒；Windows进程查询和接口核对本身也需要时间。先核端口PID、执行脚本，再核观策的app_id/source_root/data_dir；runtime还须通过本仓库token访问其运行状态，避免接管另一个数据目录的同名程序。已有同源后台接管监测，不重绑、不重建会话。其他来源占用端口时显示blocked，只记录冲突，不杀进程、不抢端口。进程尚在但接口未就绪只等待，网络异常、模型耗时或轮询错误均不构成强杀理由。

进程退出后按2、4、8…秒退避，上限300秒；10分钟内启动5次后冷却15分钟。稳定运行60秒重置失败阶数。持久日志包含开始、就绪、退出、下一次尝试和冲突；完整状态在status.json。监督器暂停后不再拉起服务，避免用户主动停止被立即重启。

计算机休眠或检查延迟超过60秒时记录wake_or_delay，醒来仅重新核对存活，不重放提示词或补造模型任务。runtime自身将意外中断的running任务标interrupted，不自动重放；queued任务仍按原持久队列执行。监督器不恢复未知副作用、不把平台发送成功当作手机已显示。

## 日常入口

仓库根目录执行：

```powershell
# 启动或接管整套后台；不打开浏览器。
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\start-supervisor.ps1 -NoBrowser

# 停整套后台：先停监督器与输入/调度，再请求取消任务，停止runtime，关闭观策。
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\stop-supervisor.ps1 -StopServices

# 仅停止异常恢复，保留各服务继续运行。
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\stop-supervisor.ps1
```

停止脚本只处理本仓库同源端口进程，身份不符立即报错。任务取消会保留会话、消息和绑定；已完成的外部操作不会自动回滚。runtime取消等待最长30轮，然后停止其本仓库进程。单独从任务管理器终止子服务会被视为异常退出并拉起；需要主动停机时使用上述完整停止入口。

## 当前用户登录启动（可选）

```powershell
# 先预览，不改变登录设置。
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\install-login-startup.ps1 -Preview

# 安装当前用户Startup快捷方式，不要求管理员、不创建桌面Codex automation。
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\install-login-startup.ps1

# 取消登录启动；已运行的后台不受影响。
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\install-login-startup.ps1 -Remove
```

快捷方式仅指向本仓库启动脚本，程序和日志不复制到Startup。它在登录后生效，不代表关机后仍运行；电脑须联网且不休眠。安装验证过的只是当前用户快捷方式的创建、读取与删除，实际注销/重新登录仍需现场核验。

本机Windows PowerShell默认限制运行脚本，因此快捷方式仅对该次PowerShell使用RemoteSigned；没有修改系统/用户永久执行策略。若组织策略强制禁用脚本，脚本会报错，不会自动修改组织设置。安装时保存可用codex/node可执行文件位置到tools.json，供登录环境补充PATH，不复制账号令牌或桌面管道。软件升级导致旧程序路径失效时需重新运行启动/安装脚本更新路径。

## 验证边界

`python -m unittest discover -s tests -p test_supervisor.py`使用隔离端口和受控Python进程，实际终止后核对新PID恢复；还覆盖外来端口保护、执行脚本身份、重复崩溃退避、暂停、时间跃迁不改任务数据库，以及隔离Startup目录的真实快捷方式安装/读取/移除。模型调用0，不启动生产通道、不修改真实Startup目录。真实五进程部署与重新登录由部署记录另行说明。
