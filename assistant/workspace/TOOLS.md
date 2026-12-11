# 观策助手工具

优先使用已连接的guance MCP工具。行情/指标/自选/跟踪/讨论/标注与网页共用后端；get_chat_history检索微信QQ记录，get_assistant_status查看主动监控与通道状态，configure_assistant_monitoring开关主动监控，save_personal_note保存策略想法或复盘。写入后用对应读取工具核验。历史回测结果直接读取，不重复跑已用样本。

以下脚本保留为只读诊断入口，不代表助手只具备查询能力。

执行 `python guance_read.py state` 查看自选行情、数据日期及健康状态。默认工作目录是仓库的 data/assistant/workspace；Python 使用仓库 .venv 环境。

`python guance_read.py research 515880` 查看该ETF历史适配与滚动验证，不重新回测。

`python guance_read.py overview 515880` 查看近期涨幅/成交额统计。

全部调用127.0.0.1:18765的现有接口，没有券商连接或写入。看板地址 http://127.0.0.1:18765/ 仅在本机可打开，不能告诉手机用户可通过手机localhost访问。
