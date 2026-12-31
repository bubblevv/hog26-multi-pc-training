# 贡献说明

## 提交前检查

请使用 Python 3.11 或更高版本，在本地编译固定版本的离线模拟器，然后运行与修改相关的测试。

```bash
python -X utf8 setup_arena.py
python -X utf8 -m unittest -v test_arena.py test_distributed_train.py
```

训练产物、下载的回放、编译文件和本地报告不应提交。它们已经列在 `.gitignore` 中。提交代码时请说明使用的 Python 版本、操作系统和模拟器提交哈希。

## 多机训练结果

多机训练只提交代码和文档。`output/distributed/` 中的 manifest、分片结果和模型属于实验产物，应该保存在实验者自己的共享存储中。合并结果前请保留 manifest 的哈希和所有 worker 的结果文件，便于复核。

## 代码约定

训练和评测代码必须保持确定性的随机种子、成对换边和训练验证隔离。新增的训练入口应提供小规模单元测试，并拒绝版本不匹配的模型或分片结果。
