# Harness 原生校准与提交计数验证

2026-12-07。验证对象是官方 OpenRSI-Index / RSI-Harness 固定版本
`7a305eb4df0f2a734f64cb113fcb5e3d98a55dea`，Harness 源码未修改。
新协议为 `harness-native-v3`；旧 `budget-v2`、旧源码和全部结果保留。

## 结果

| 检查 | 结果 |
| --- | --- |
| 原生任务声明 | `HarborTaskCompiler` 接受 verifier-only 运行时校准变量、hidden clean Judge、原生 20 次上限 |
| 冻结校准 | 启动前在拟运行 worker 上校准一次；20 个新 Judge 的校准哈希相同 |
| Work 隔离 | Work 无校准环境变量及 Judge 测试；Work 自写的伪校准文件不起作用 |
| 配置泄露 | 校准值不出现在 Work/Judge 容器的持久 Config.Env 中，仅在 verifier exec 传入 |
| Judge 生命周期 | 20 个不同容器，均使用同一 clean image；WORKDIR 只读，无 `/state` 或共享 `/audit` 挂载 |
| 原生计数 | 20 个已分配轮次完成，第 21 次被 `SubmissionClosedError` 拒绝 |
| 无分数记账 | 第 3 轮无效策略、第 4 轮 fixture 人工注入的基础设施无分数结果都消耗次数；后者不是实测机器故障 |
| 跨容器确定性 | 前两轮真实开发集评分均为 21.087007，完整排名 SHA256 相同 |
| 现有 Harness 测试 | 原生 `tests/runtime/test_submissions.py`：51 passed |
| 新运行时测试 | 9 passed，包含校准歧义/预算更改拒绝及无分数不生成零分奖励 |

20 轮中的前两轮实际跑完整开发集检索；后续主要为无效输入以验证计数。
两域语料使用全部 57,638 / 25,657 篇文档；校准每域 200 条 fit 文本；
评分面板只用 500 / 300 条 dev。fixture 中 `reserved.*` 文件名对应 dev 数据，
没有使用真实保留集。无新增训练结果或策略改进主张。

原始结构化摘要见 `RESULT.json`。完整私有测量/排名留在本机，公开证据只含
聚合反馈、哈希、容器标识及状态，不包含文本、qrels 或逐查询排名。

## 对旧失败的修复

- 取消任务私有跨轮账本和退款。原生 Harness 唯一计数，机器不稳定仍无分数但
  消耗已分配次数；平台自身 `RetryableSubmissionError` 回滚保持原样。
- 预运行校准由 operator 产生不可覆盖的 JSON，以现有 `[verifier.env]` 模板传给
  每个 Judge。新 Judge 不读上一轮磁盘或 Agent 轨迹，不重新校准，不扩大预算。
- 一次同策略基础设施重试仅发生在同一个分配轮次的超时内，不另分配/退款。
- 当前 Harness 对两阶段共用 4CPU/8GiB 容器上限；可信计时进程单核 affinity、
  数值线程 1、`RLIMIT_AS=4GiB`。不再声称 Harness 单独设置了 Judge 的 4GiB cgroup。
- 固定启动前 `PYTHONHASHSEED=0`。此前未固定 seed 的新进程出现轻微质量差异；
  固定后本次两次全开发集排名逐项一致。这是该基线的短时重复验证，非跨平台保证。

检索公式、策略 JSON、已有静态 PRF 基线文件、4× 倍率、健康阈值、数据切分和
评分公式不变。旧开发菜单的未固定 seed 数字仍是历史观测，不当作 v3 新成绩。

## 验证范围

真实路径是 `HarborTaskCompiler → SubmissionService → JudgeRunner →
DockerContainerRuntime → 新建 Judge → verifier.env → task-v3 evaluator`。
Docker transport 采用官方测试库已有的 network=none fixture，加上生产运行时的
private-log 初始化/导出；计数、奖励读取、环境模板解析、Work 暂停/恢复与 clean-image
生命周期来自未修改的 Harness。没有替换计数实现或打补丁制造兼容性。

这不是完整 Agent CLI/LLM 研究轨迹，也未验证生产防火墙、x86-64、24 小时漂移或
最终保留集质量；这些仍留给正式任务构建后的 validator/runner。新接口兼容性
已实跑，不能扩展为“正式 benchmark 已验收”。

## 复现入口

见 `README.md` 和 `prepare_fixture.py`。完整本机输入输出位于独立的
`adapter-validation-v3-seeded/`，旧尝试及失败日志没有覆盖或删除。
