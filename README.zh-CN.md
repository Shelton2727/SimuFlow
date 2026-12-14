# SimuFlow 中文说明

面向科研仿真结果的轻量级工具，适用于求解器导出的标准 CSV 时序数据。当前版本 0.3.0 支持批次校验、时间轴检查、SHA-256 指纹、SQLite 入库、重复导入跳过、身份冲突回滚及统计汇总。无需第三方运行时依赖，要求 Python 3.10 或更新版本。

在项目目录运行：

```sh
python -m simuflow validate examples/manifest.json
python -m simuflow ingest examples/manifest.json --db demo.sqlite
python -m simuflow summary --db demo.sqlite
python -m unittest discover -s tests -v
```

示例为人工构造的合成数据，不来自任何真实工程。工具只负责结构校验，不保证物理正确性；支持参数网格、本地批处理（1–8 并行）、自定义 Python 驱动、CSV 列名适配、特征导出、HTML 可视化报告与可选机器学习代理模型评价及候选排序。另有可选 Tk 本地桌面操作入口；尚未实现商业求解器原生集成、分布式调度或模型线上服务。详细格式和限制见英文 README。

完整算例请参阅 [工作流指南](docs/workflow.md)，示例使用人工构造的指数衰减数据，不代表真实物理仿真。

桌面启动：`python -m simuflow.desktop`（需要 Tk 和图形桌面环境）。
