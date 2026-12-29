"""Build an offline readable experiment report from the measured files."""

import json
from pathlib import Path
from html import escape


def read(p):
    return json.loads(Path(p).read_text(encoding="utf8"))


scores = read("report.json")
pure = read("ablation.json")
cases = read("challenge.json")
page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>证据选择实验 · 北辰商贸</title>
<style>
body{font:16px/1.7 system-ui,'Microsoft YaHei';margin:0;background:#edf3f5;color:#153240}
main{margin:auto;max-width:960px;padding:28px}
header,section{background:white;padding:24px;border-radius:18px;margin:15px 0}
header{background:#113b45;color:white} small{color:#9bead2;letter-spacing:.12em}
h1,h2,p{margin:6px 0}table{width:100%;text-align:left;border-collapse:collapse}
td,th{padding:10px;border-bottom:1px solid #dee8eb}
strong{color:#09725a}em{color:#b44022;font-style:normal}
summary{cursor:pointer}details{padding:12px 0;border-bottom:1px solid #dae5e8}
</style><main>
<header><small>北辰商贸　/　实验 03　·　CPU LoRA</small>
<h1>模型能挑出正确的证据吗？</h1>
<p>504 道合成训练题 · 60 道验证题 · 90 道测试题 · 12 道额外挑战题</p></header>
<section><h2>同模板测试 · 按题计分</h2>
<table><tr><th>配置</th><th>整合 /30</th><th>引用 /30</th><th>拒答 /30</th><th>总计 /90</th></tr>"""
for label, r in [
    ("底模 · 有词面特征", scores["baseline"]),
    ("LoRA · 无词面特征", pure["tuned"]),
    ("LoRA · 有词面特征", scores["tuned"]),
]:
    page += (
        "<tr><td>"
        + label
        + "</td>"
        + "".join(f"<td>{r['by_type'][t]}</td>" for t in ["整合", "引用", "拒答"])
        + f"<td><strong>{r['exact']}</strong></td></tr>"
    )
page += """</table><p>文字匹配规则也能答对全部 90 道模板题。模型可能依赖相同的关键词，不能由此推断它理解了制度。引用和拒答由程序按证据编号组装。</p></section>"""
counts = [sum(int(c[k]["correct"]) for c in cases) for k in ["base", "lora"]]
page += f"""<section><h2>手写挑战题 · 严格比对证据编号</h2>
<p>底模 {counts[0]} / 12　　LoRA <em>{counts[1]} / 12</em>　　展开可查看原文与模型输出。</p>"""
for c in cases:
    mark = "<strong>命中</strong>" if c["lora"]["correct"] else "<em>偏差</em>"
    page += f"<details><summary>{mark}　{escape(c['q'])}</summary>"
    for i, t in c["chunks"].items():
        page += f"<p>[{i}] {escape(t)}</p>"
    page += "<p>预期证据　" + escape(str(c["expected"])) + "</p>"
    for k in ["base", "lora"]:
        page += f"<p>{k}　{escape(c[k]['answer'])}</p>"
    page += "</details>"
page += "</section><section><h2>训练记录</h2><table><tr><th>轮次</th><th>训练损失</th><th>验证集完全命中 /60</th></tr>"
for r in scores["history"]:
    page += (
        f"<tr><td>{r['epoch']}</td><td>{r['loss']}</td><td>{r['valid_exact']}</td></tr>"
    )
Path("report.html").write_text(
    page + "</table></section></main></html>", encoding="utf8"
)
