# 作品集恢复与复核

作品集 v12 SHA-256 为 `15f48d84a9bc34a3fb4d299aa1a316499bd2a8f7d70bfe7a3dca82f19b4f4a4a`。
GitHub main 提交 `df3a3e0c13e72172b951de2f36bf03c0dfdebf64`、历史全产品分支 `4061e93a2718016b24275abe89742e6dffe983fa` 和 Release v1.0.0 共用文件树 `2ad1894a9239c1d10469de9583539a5eb3dfe200`。
原树已以 Git bundle 复核。GitHub 精确历史分支启用了禁止更新、删除和强推的 [保护规则](https://github.com/BillZhao626/customer-complaint-intelligence/rules/29096780)。

安装锁定依赖并构建后，执行 `python -B review.py --port 8790`。归档及构建入口的离线回归通过 `python -B verify_review.py`。
验收实拍使用 Edge 和作品集对应的 CSS 视口、zh-CN、Asia/Shanghai、DPR 2。作品集 P02 是目录，P21 是工程及下载说明。
本机交付目录保存 PDF 提取原图、完整 PNG、浏览器操作脚本和逐张并排图。表内路径相对于该证据目录。

| 页码 | 实际操作与可见结果 | 源码入口 | 原图 | 实拍 | 状态 |
|---|---|---|---|---|---|
| P01 | 封面：收件箱、办公椅表扬、原版 Copilot | p5b5.tsx + review.py | `original/P01.png` | `validated/P01.png` | 通过 |
| P03 | 南山收据搜索、列表状态和会话 | p5b5.tsx + review.py | `original/P03.png` | `validated/P03.png` | 通过 |
| P04 | 瑜伽垫原信、三个情绪与意图字段、保存运行记录 | p5b5.tsx + review.py | `original/P04.png` | `validated/P04.png` | 通过 |
| P05 | 礼貌但负向的磕碰投诉，三轴独立 | p5b5.tsx + review.py | `original/P05.png` | `validated/P05.png` | 通过 |
| P06 | 咖啡机、门店表扬与渗水的逐项原文依据 | p5b5.tsx + review.py | `original/P06.png` | `validated/P06.png` | 通过 |
| P07 | 商品负面排行与门店投诉排行，分母及排序 | research.tsx + R5Insights | `original/P07.png` | `validated/P07.png` | 通过 |
| P08 | 宁波天一店 × 家用电器，两条交叉成员 | research.tsx + R5Insights | `original/P08.png` | `validated/P08.png` | 通过 |
| P09 | 门店排行下钻衬衫开线邮件，原信、事项和原句 | research.tsx + /api/research/member | `original/P09.png` | `validated/P09.png` | 通过 |
| P10 | 西湖店耳机表扬及跟进待办 | p5b5.tsx + review.py | `original/P10.png` | `validated/P10.png` | 通过 |
| P11 | 咖啡机渗水，接续已做的检查 | p5b5.tsx + review.py | `original/P11.png` | `validated/P11.png` | 通过 |
| P12 | 咖啡机磕碰分为售后和物流两条记录 | p5b5.tsx + review.py | `original/P12.png` | `validated/P12.png` | 通过 |
| P13 | 礼盒损坏，保留周六时限及库存配送核查 | p5b5.tsx + review.py | `original/P13.png` | `validated/P13.png` | 通过 |
| P14 | 南山门店小票额外费用，单列账单核查 | p5b5.tsx + review.py | `original/P14.png` | `validated/P14.png` | 通过 |
| P15 | 浦东办公椅表扬，完整保存回复并减少追问 | p5b5.tsx + review.py | `original/P15.png` | `validated/P15.png` | 通过 |
| P16 | 鼓包后续安全核查，照片为可选材料 | p5b5.tsx + review.py | `original/P16.png` | `validated/P16.png` | 通过 |
| P17 | 编辑保存 v2，并在右侧打开审核与版本记录 | p5b5.tsx + review.py | `original/P17.png` | `validated/P17.png` | 通过 |
| P18 | 风险禁止批准，输入事实复核意见并真正退回 | p5b5.tsx + review.py | `original/P18.png` | `validated/P18.png` | 通过 |
| P19 | 质量工作台、混淆矩阵、78/80与错误案例下钻 | r8-quality.tsx + /api/research/classification | `original/P19.png` | `validated/P19.png` | 通过 |
| P20 | 历史瑜伽垫原信、两个完整原稿、逐版本人工评价 | review.py + portfolio-case-metrics.json | `original/P20.png` | `validated/P20.png` | 通过 |

封面早期演示的历史队列有 22 封。正式下载包冻结了 14 封可公开回放。本次保存这两份原始证据，并恢复「载入邮件」控件，支持通过随包回放重复载入且无需私人研究目录。
已实际点击邮件载入与分析入口，14 封保持唯一，付费开关为关闭。封面补拍为 `P01-restored.png`。
P09 实拍同时记录作品集原例 B7-020 与门店排行下钻 B7-032。P19 额外保留错误邮件原文和回复质量页实拍。
当页脚位置、队列时间或鼠标焦点受运行状态影响时，以相同原信、结果、控件和原界面规则核验。
