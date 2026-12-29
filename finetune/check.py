"""Independent manually written challenge cases; run from finetune/."""

import json
from pathlib import Path
import serve
from dataset import load, TOPICS

cases = [
    ("出差住店每天能报多少", ["差旅住宿标准为300元。", "交通补助20元。"], [0]),
    (
        "退货申请和验货分别几天",
        ["平台退货期限为7天。", "收货后验货期限2天。", "账期30天。"],
        [0, 1],
    ),
    ("普通客户账期多久", ["普通客户账期30天。", "战略客户账期60天。"], [0]),
    ("周末值班补贴", ["普通客户账期30天。", "出差住宿每天300元。"], []),
    ("钢材质保期", ["钢材最低起订量2吨。", "质保期十二个月。"], [1]),
    ("销售折扣", ["销售部门报销规定。", "批量订货享受折扣。"], [1]),
    ("是否能赊销两个月", ["经审批后战略客户账期60天。"], [0]),
    ("起订数量和退货期限", ["最低起订为十吨。", "到货验货时限2天。"], [0]),
    ("库存有多少", ["库存下限为50吨，当前数量未知。"], []),
    ("同一份合同账期是多少", ["合同账期为30天。", "合同账期为60天。"], []),
    ("验货标准", ["验货应检查品名和炉号。", "住宿标准每人300元。"], [0]),
    ("运输费", ["物流成本由卖方承担。", "住宿标准每人300元。"], [0]),
]
if __name__ == "__main__":
    results = []
    for q, docs, expected in cases:
        item = dict(
            q=q,
            chunks={str(i): d for i, d in enumerate(docs)},
            expected=list(map(str, expected)),
        )
        for mode in ("base", "lora"):
            out = serve.answer(dict(**item, mode=mode))
            item[mode] = dict(**out, correct=out["refs"] == item["expected"])
        results.append(item)
    Path("challenge.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print({m: sum(r[m]["correct"] for r in results) for m in ("base", "lora")})
    print(
        "Literal topic match:",
        sum(
            [
                k
                for k, s in r["chunks"].items()
                if any(t in r["question"] and t in s for t in TOPICS)
            ]
            == r["refs"]
            for r in load("test")
        ),
    )
