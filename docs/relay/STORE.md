# Relay Store 模拟企业

应用以 `--state` 下的 `chat.sqlite3` 保存业务和客户会话。首次创建导入固定时点 2026-12-09 的合成账本。重复启动保留实际请求和回执。用新目录可复现种子，无需访问外部商城。

种子包括 16 款商品、59 个 SKU、80 笔订单、81 个订单明细、4 家门店、12 个模拟客户、235 条实存库存、56 个运单和 3 条退款记录。客户演示账号只看到自己名下的订单。退换政策按商品类别、签收时点与入口状态核对。

- 帆布包示例查询到西门自提点未签收。
- 圆领上衣的 L 无货、XL 待确认、XXL 有货。库存查询的路径保留记录来源。
- REF-4401 实际读取 ¥62.00 的退款处理中。RJT-301 查询到已购两双、发运记录关联一件。
- 客户明确点击「确认并登记核查」后，同一 SQLite 事务保存核查申请、凭证哈希和唯一业务回执。重复操作返回原结果。客服核查把该申请推进到正在核查。回复回传继续关联当前审核版本，售后申请保留自己的状态。
- `python -B -m unittest tests.test_relay_store` 检查新库、作用域及无授权时零回执。`scripts/verify_relay_browser.cjs` 复演客户、客服、管理、上传凭证、回执与查看进度。

订单、商品变体、物流包裹和确认写入的关系参考了 [τ²-Bench 零售规则](https://github.com/sierra-research/tau2-bench/blob/main/data/tau2/domains/retail/policy.md) 和 [Olist 数据说明](https://www.kaggle.com/olistbr/brazilian-ecommerce/home/)。
