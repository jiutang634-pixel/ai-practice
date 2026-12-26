# 北辰商贸 · 知识库阶段演示

对应《项目实战》§2.9。使用合成制度、四个固定身份和本地 SQLite，无需配置模型密钥即可验证权限差异。界面直接使用浏览器原生 JavaScript。仅用于本地演示，请勿暴露到公网或导入真实业务资料。

## 本地运行

在 Windows 安装 Python 3.12 或 uv 后，双击 start.cmd。首次运行需要联网安装依赖。等窗口提示启动成功，访问 http://127.0.0.1:8731 。保持窗口打开，结束时按 Ctrl+C。也可以从仓库根目录手动执行以下命令。

~~~powershell
cd knowledge
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8731
~~~

演示口令为 `demo123`，可在启动前通过 KB_DEMO_PASSWORD 覆盖。管理员可以维护所有知识单元，提问仍受数据权限约束。首次运行自动建立 .local/demo.db，刷新页面不会重置数据。

## 三分钟演示

1. 选择林晓，问「差旅住宿标准是多少？」并展开来源，核对每人每天 300 元。再问「高管薪酬上限是多少？」查看拦截。可再试「住宾馆能报多少？」观察同义词重查。
2. 切换到周宁，问同一个薪酬问题，展开来源查看 12 万元的合成示例。再问一次，形成高频候选。管理层陈远即使不在人力部也可查看。
3. 问「海外仓保险费率？」观察缺口登记。切换管理员，打开运营与审核，核对日志、榜单和缺口。在 FAQ 审核中核实来源，填写标准答案并发布。周宁重问命中 FAQ，林晓仍被拦截。
4. 管理员在知识管理中编辑薪酬单元，取消人力部授权并保存。旧 FAQ 失效。切回周宁重问应被拦截。演示结束后恢复原授权。
5. 批量上传 UTF-8 Markdown、TXT、DOCX 或有文本层的 PDF。新片段默认无人可读，在编辑与授权中勾选目标对象。扫描件、旧版 DOC、超大文件不在支持范围。

| 销售部 | 人力部 |
| --- | --- |
| ![销售部被拦截](evidence/sales.png) | ![人力部核对依据](evidence/hr.png) |

[知识管理截图](evidence/units.png) · [运营与审核截图](evidence/stats.png)

## 实现与复现

- main.py 处理会话、SQLite、授权、问答、审核和审计。engine.py 处理文件解析、分片、检索和回答。static/ 提供三个工作界面。
- 每次在当前启用单元上计算字符 TF-IDF 余弦和双字覆盖率，取最多六条候选。零命中且存在同义词时重试一次。鉴权后至多取三条证据。无权限时不调用生成接口。追问按特定开头或结尾附加同一会话的上一问，重新检索。
- 离线模式返回原文摘录。可选配置 KB_CHAT_URL 为完整的兼容 chat/completions 的 HTTP 地址、KB_MODEL 为模型名、KB_KEY 为访问密钥。配置后问题与授权片段会发送至该服务，请只使用允许外发的合成数据。模型失败时标记回退。界面通过 SSE 分段传输已生成的结果。
- FAQ 采用规范问法匹配与 SQLite 保存，发布内容须由管理员核对，命中时复核来源。修改知识后清空已发布缓存，需重新审核。未命中记录按原问题计数。
- 进入 knowledge 后运行下面的命令。浏览器脚本另需本机 Chrome，使用临时库和 18731 端口，更新 evidence 下的截图，不修改演示库。

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
uv pip install --python .venv\Scripts\python.exe playwright==1.66.1
.\.venv\Scripts\python.exe tests\browser_demo.py
~~~

## 适用范围

固定账号共享演示口令，日志与附件解析只适用于受控本地环境。上传仅限可信样本。没有生产级账号治理、语义向量服务、异步队列、Redis 或完整长期会话记忆。当前工具选择由规则驱动，模型接口只负责可选生成。未实测外部模型调用。
