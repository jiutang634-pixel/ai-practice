"""Synthetic, source-disjoint policy QA. No real customer records."""

import json
import random
from pathlib import Path

TOPICS = {
    "住宿": ("差旅住宿报销上限", "元"),
    "餐饮": ("出差餐饮补助标准", "元"),
    "交通": ("市内交通报销限额", "元"),
    "账期": ("客户赊销账期上限", "天"),
    "验货": ("到货验货时限", "天"),
    "退货": ("异常退货申请期限", "天"),
    "折扣": ("销售折扣审批阈值", "%"),
    "质保": ("钢材质保期限", "月"),
    "库存": ("安全库存下限", "吨"),
    "起订": ("最低起订量", "吨"),
}


def sample(i, rng):
    topics = rng.sample(list(TOPICS), 4)
    kind = i % 6
    scope = f"项目{i:04d}"

    def fact(topic):
        label, unit = TOPICS[topic]
        return f"{scope}的{label}为{rng.randint(2, 90)}{unit}。"

    facts = [fact(t) for t in topics]
    targets = {0: [0, 1], 1: [0, 2], 2: [0], 3: [1], 4: [0], 5: [0, 1]}[kind]
    tags = ["整合", "整合", "引用", "引用", "拒答", "拒答"]
    # Two refusal types: question has no evidence, or only partial evidence.
    keep = [1, 2, 3] if kind == 4 else [0, 2, 3] if kind == 5 else [0, 1, 2]
    rng.shuffle(keep)
    chunks = {f"S{j + 1}": facts[k] for j, k in enumerate(keep)}
    refs = [f"S{j + 1}" for j, k in enumerate(keep) if k in targets]
    labels = "和".join(topics[t] for t in targets)
    question = rng.choice(
        ["请列出{}的规定", "{}的标准是什么", "想了解{}的具体要求"]
    ).format(labels)
    missing = [topics[k] for k in targets if k not in keep]
    return dict(
        group=scope,
        question=question,
        chunks=chunks,
        refs=refs,
        missing=missing,
        answer=compose(chunks, refs, missing),
        category=tags[kind],
    )


def compose(chunks, refs, missing):
    return "".join(f"{chunks[k]}[{k}]" for k in refs) + (
        "资料不足，请补充" + "、".join(missing) + "条款。" if missing else ""
    )


def build():
    rng = random.Random(906)
    Path("data").mkdir(exist_ok=True)
    start = 0
    for name, n in (("train", 504), ("validation", 60), ("test", 90)):
        with open(f"data/{name}.jsonl", "w", encoding="utf8") as f:
            for i in range(start, start + n):
                f.write(json.dumps(sample(i, rng), ensure_ascii=False) + "\n")
        start += n


def load(name):
    return [
        json.loads(s)
        for s in Path(f"data/{name}.jsonl").read_text(encoding="utf8").splitlines()
    ]


if __name__ == "__main__":
    build()
