# 中国消费追踪

[打开看板](https://www.techdrafts.com/china-consumer-data-dashboard/) · [发布档案](https://www.techdrafts.com/china-consumer-data-dashboard/#archive) · [指标库](https://www.techdrafts.com/china-consumer-data-dashboard/#library) · [70 城房价](https://www.techdrafts.com/china-consumer-data-dashboard/#cities) · [数据说明](https://www.techdrafts.com/china-consumer-data-dashboard/#methods)

看板按报告期追踪中国消费。首页并列显示社零总额与除汽车以外的零售增速，提供城乡、商品、餐饮和 16 类限额以上商品的明细。指标库还可查居民收支、物价、就业、房地产、货币、宏观经济与快递。每个指标可选有数据的口径、查看原值并下载 CSV。网址保留选择。

[发布档案](docs/ARCHIVE.md) 可按统计月份和发布日期查看社零季调环比的历次修订，查阅停发说明、缺期与口径调整，核对汽车行业数据和上市公司两地披露。可下载 [SQLite 数据库](https://www.techdrafts.com/china-consumer-data-dashboard/edition.sqlite) 与 [修订明细](https://www.techdrafts.com/china-consumer-data-dashboard/vintages.csv)。

[逐条查看原表复核结果](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?tab=coverage&review=1)。原先待核的 88 条记录中，84 条与原表数值一致，4 条与原表显示的整数精度相符。扩大核查范围后，另更正 14 条汽车类数据。2013 年 5 月乡村零售额保留两种记录，图表采用当期发布稿数值。复核表可导出 CSV，包含原稿链接、表格位置和文件校验值。

[历史证据核查](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?tab=coverage&proof=1) 收录 3207 项核查结果。2016-2017 年有 11 期财政报告按单月公布主要税种收入。[查看 66 条单月记录](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?tab=coverage&proof=tax)，其中 55 条来自财政部原文，11 条为按月计算的 5 项税收合计。累计栏保留缺口。

## 构建和验证

在仓库根目录使用 Python 3.12。构建后的 `_site/index.html` 含字体、数据和脚本，双击即可离线使用。原有 8 个主题页面地址跳转到相应的指标库分类。

```sh
python -m pip install -r requirements.txt playwright
python -m pytest -q
python -m pipeline.build --out site-data
python -m pipeline.audit --site-data site-data --offline --report-dir audit_reports
python -m pipeline.dashboard
python tools/check_tracker.py
python -m pipeline.edition verify _site
python tools/check_archive.py
```

浏览器测试使用本机安装的 Chrome。发布流程先核查源数据和中间结果，再对实际发布的 HTML 做交互测试。只有 `_site/` 进入 Pages。数据文件、抓取程序和测试留在仓库。

## 数据维护

- `data/archive/` 保存来源，`data/series/` 和 `data/panels/` 保存观测值，`data/catalog.json` 登记指标。根目录早期迁移档案用于查找历史链接，不再从旧工作簿生成图表。
- 已有定时更新继续抓取统计局、央行和快递数据。最后一次每日轮询另查居民收支、70 城房价、财政、贷款及 1-2 月合并零售发布稿。运行 `python -m pipeline.supplement --check` 只试读，去掉 `--check` 后导入新增期间。该任务不自动改写往期发布值。
- 更新后运行 `python -m pipeline.reconcile` 同步零售表格、网上商品差分与占比、目录起止期。再按上述流程验证。若补充来源不可用，独立来源仍可更新，任务会报告失败。
- 查看 [重建记录与参考项目](docs/REBUILD.md) 了解口径、补录、未纳入的数据及核验边界。旧文档中关于界面、数据覆盖和发布状态的描述仅适用于旧版。
