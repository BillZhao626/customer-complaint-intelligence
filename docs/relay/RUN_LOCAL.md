# Relay 本地工作台

在仓库根目录安装 `requirements.lock.txt`。进入 `web-client` 执行 `npm ci` 和 `npm run build`，回到仓库根运行 `python -B relay.py`。

| 入口 | 操作 |
|---|---|
| `http://127.0.0.1:8792/` | 登录客服后查看原邮件工作台、质量评测和聊天队列 |
| `http://127.0.0.1:8792/customer/` | 选择模拟订单，咨询、提交凭证或明确授权本地核查 |
| `http://127.0.0.1:8792/management/` | 在邮件和聊天洞察之间切换，由聚合回到原文及同案回执 |

访问码由本机实例生成，位于 `--state` 目录的 `staff-access.json`。默认目录为 `.local/p4/relay-portfolio`。同一路径重启会保留业务记录。原作品集离线入口仍是 `python -B review.py`。

客服审批依据当前草稿的版本、正文哈希及已保存的审批事件。质量检查的输出是独立的门禁证据。回传由本地审批后的同一草稿产生，管理端只读该会话的审计投影。客户侧显示客服回复正文，客服与管理端保留回执。

浏览器回归可在离线实例中运行 `node scripts/verify_relay_browser.cjs 8792 .local/p4/relay-portfolio .local/relay-browser`。Node 需要已有的 `playwright-core`，也可以通过 `RELAY_PLAYWRIGHT` 指定其模块路径。检查包内档案运行 `python -B verify_review.py`。
