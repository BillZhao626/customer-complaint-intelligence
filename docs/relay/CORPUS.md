# 首轮客户案例

冻结 `relay-corpus-20261209-v1` 含 25 个独立来源父案家族。开发 11、确认 10、备用 4。每案有原始记录定位、来源窗口哈希、体裁、使用范围、模拟订单、完整正文和开发参考。原始客户资料和完整案例册保留在本机。

- **EComStage** 的发布版含 4,804 行。逐案读取客户轮次，核对二次发布重复线索，排除跳转链接、题目、预设答案及客户不可见的结果。案例包括来自真实中文客服会话的上游脱敏英译，以及根据具体客户动作重新写的中文邮件。 [发布方与数据](https://github.com/KYuuto1006/EComStage/blob/8619300ccba42d231234d8cbf569d8e116fcc49e/filtered_data.json)
- **Olist** 的发布者接口下载件含 99,224 条评价。正文在本机阅读，保留顾客对包装、速度、晚到或商品问题的并列表达。葡语原评价和改编限本机。 [Olist 发布者](https://www.kaggle.com/olistbr/brazilian-ecommerce/home/)
- **CSDS** 使用发布者验证集 800 条中的中文客户轮次。两起记录的改编仅供本机演练。 [CSDS 原论文](https://aclanthology.org/2021.emnlp-main.365/)
- **ABCD** 使用 MIT 许可的发布版本和去实体轮次。案例保留角色扮演来源，去除身份名称、邮箱和账号槽。 [ABCD 与许可](https://github.com/asappresearch/abcd/tree/6b8700ce67c6b37b062dd7a60abc76d7ef832a97)

本批 18 案允许提交已冻结的脱敏／改写正文供开发模型调用。名单中没有新的正式独立 Gold。25 案均为本机材料。数据集包含的背景不直接作为订单事实，业务状态在独立的 SQLite 种子定义中维护。

初始案例册 SHA-256 为 `a9aea46a42a2956bba07e799753c820c9744fcbf31321387af78e217f96656dd`。以实际运行中的 Relay 执行 `python -B -m scripts.relay_casebook CASEBOOK OUTPUT --port PORT`。开发组经正常客户 API 完成 11 父案、13 个客户轮次的离线首轮记录。保留实际上屏答复和首次失败。确认及备用组的首次比较保留给后续候选质量评测。
