# SimuFlow 中文说明

面向科研仿真结果的轻量级工具，适用于求解器导出的标准 CSV 时序数据。当前版本 0.1.0 支持批次校验、时间轴检查、SHA-256 指纹、SQLite 入库、重复导入跳过、身份冲突回滚及统计汇总。无需第三方运行时依赖，要求 Python 3.10 或更新版本。

在项目目录运行：

```sh
python -m simuflow validate examples/manifest.json
python -m simuflow ingest examples/manifest.json --db demo.sqlite
python -m simuflow summary --db demo.sqlite
python -m unittest discover -s tests -v
```

示例为人工构造的合成数据，不来自任何真实工程。工具只负责结构校验，不保证物理正确性；暂未实现求解器自动执行、分布式调度或机器学习训练。详细格式和限制见英文 README。
