# 知识库微调 · 中文证据选择与可追溯回答

[离线报告 HTML](report.html) · [可视化截图](results.png) · [逐题预测](predictions.jsonl) · [挑战题原始结果](challenge.json) · [适配器](adapter/adapter_model.safetensors)

## 实际完成的训练

在 CPU 上对 [UER 中文两层 RoBERTa](https://huggingface.co/uer/chinese_roberta_L-2_H-128) 的掩码语言建模头做 LoRA 监督微调。输入问题及一段候选文本，比较掩码位置“是”和“否”的概率，按 0.5 阈值筛出证据。回答程序拼接选中的原文与来源编号，按已知主题检查缺失部分并给出补充提示。权限由业务服务先过滤。该实验训练的是证据判断能力，未训练通用生成式模型。可选的 Qwen2.5-0.5B-Instruct 只做本地推理对照，不共享这份适配器。

训练 504 题（1512 对问题与片段），验证 60 题，测试 90 题。按模拟项目编号隔离，各集合复用十个主题、句式和业务模板。数据种子 906，PyTorch 种子 42，batch 32，AdamW 学习率 0.001，LoRA rank 16、alpha 32、dropout 0.05。训练 77,824 个参数，总参数 3,282,696。主实验 6 轮，按验证集完全匹配选最早最佳轮次（第 1 轮），保存后重新加载适配器评分。无词面特征实验单独运行 12 轮，使用相同选择规则。两次都查看了同一组测试题，不能把第二次结果当作独立盲测。

| 设置 | 整合 | 引用 | 拒答 | 证据精确率 | 证据召回率 |
|---|---:|---:|---:|---:|---:|
| 底模，含词面特征 | 0/30 | 0/30 | 0/30 | 38.89% | 100% |
| LoRA，无词面特征 | 14/30 | 15/30 | 19/30 | 81.32% | 70.48% |
| LoRA，含词面特征 | 30/30 | 30/30 | 30/30 | 100% | 100% |

题级通过要求选中全部且仅选中金标准片段，同时正确识别缺失主题。精确率为正确引用数除以全部预测引用数，召回率为正确引用数除以所有应引片段数。指标检验引用集合与缺项，不评价自由生成质量。底模倾向选中所有片段，故完全命中为零但召回率很高。

**主要局限**　主实验把问题与片段的双字重合数作为共同输入特征。直接按主题字面匹配同样能得到 90/90。手写的 12 道改写、相近条款和冲突挑战题中，按证据集合计底模 1/12，LoRA 4/12。普通客户与战略客户范围混淆、同一合同两种账期、住店与住宿同义替换均会出错。挑战题只检验引用编号，不能证明能可靠拒答或检测矛盾。真实业务应补充分层负例、同义问法及政策版本，并准备新的独立测试集。当前仅供演示，不建议据此自动作业务决策。

## 复现与启动

PowerShell 进入本目录，建议使用 Python 3.12、uv 和 curl。download.py 下载固定修订的底模并校验 SHA-256。仅做推理时使用仓库已有适配器，无需重新训练。大模型与虚拟环境未打包。

~~~powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe download.py
.\.venv\Scripts\python.exe serve.py
~~~

服务只监听 127.0.0.1:8733。知识库用管理员进入组织与配置，选择 base 或 lora 后保存，再问「差旅住宿标准是多少？」。若要使用 qwen，启动前另运行 `.\.venv\Scripts\python.exe get_chat.py` 下载约 1 GB 的 [Qwen 底模](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct)，需要可访问 Hugging Face。只运行两个业务应用的默认模式无须下载模型。

在副本中执行以下操作可重建数据、训练记录、适配器和 HTML 报告。重训会覆盖同名实验产物。不同硬件和依赖可能导致数值差异。

~~~powershell
$env:NO_LEXICAL="1"
.\.venv\Scripts\python.exe learn.py
Remove-Item Env:NO_LEXICAL
.\.venv\Scripts\python.exe learn.py
.\.venv\Scripts\python.exe check.py
.\.venv\Scripts\python.exe render.py
~~~

训练日志见 [主实验](report.json) 和 [无词面特征对照](ablation.json)。数据集位于 data/。服务可用性与结果质量分开验收，模型返回 Token 数仅用于本地统计。
