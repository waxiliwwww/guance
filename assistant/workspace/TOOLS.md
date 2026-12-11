# 本机观策只读入口

执行 `python guance_read.py state` 查看自选行情、数据日期及健康状态。默认工作目录是仓库的 data/assistant/workspace；Python 使用仓库 .venv 环境。

`python guance_read.py research 515880` 查看该ETF历史适配与滚动验证，不重新回测。

`python guance_read.py overview 515880` 查看近期涨幅/成交额统计。

全部调用127.0.0.1:18765的现有接口，没有券商连接或写入。看板地址 http://127.0.0.1:18765/ 仅在本机可打开，不能告诉手机用户可通过手机localhost访问。
