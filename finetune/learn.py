import json
import os
from pathlib import Path

import torch
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import BertForMaskedLM, BertTokenizer
from dataset import build, load, compose, TOPICS

torch.set_num_threads(3)
torch.manual_seed(42)
BASE = ".local/base"
ABLATION = os.getenv("NO_LEXICAL") == "1"
tokenizer = BertTokenizer.from_pretrained(BASE, local_files_only=True)
choices = tokenizer.convert_tokens_to_ids(["否", "是"])
batch_size = 32


def base_model():
    return BertForMaskedLM.from_pretrained(BASE, local_files_only=True)


def encode(pairs):
    # Add a lexical retrieval feature to both arms. No reference labels are inputs.
    def overlap(q, s):
        terms = {q[i : i + 2] for i in range(len(q) - 1)} - {
            "标准",
            "要求",
            "规定",
            "的具",
            "具体",
        }
        return min(4, sum(term in s for term in terms))

    prompts = [
        f"问题：{q}？依据：{s}匹配词数{overlap(q, s)}，相关吗？[MASK]。"
        for q, s in pairs
    ]
    if ABLATION:
        prompts = [f"问题：{q}？依据：{s}相关吗？[MASK]。" for q, s in pairs]
    return tokenizer(
        prompts, padding=True, truncation=True, max_length=180, return_tensors="pt"
    )


def logits(model, x):
    # Project only the masked token, not every position in the sequence.
    bert = model.get_base_model() if isinstance(model, PeftModel) else model
    h = bert.bert(**x).last_hidden_state
    pos = (x["input_ids"] == tokenizer.mask_token_id).int().argmax(1)
    return bert.cls(h[torch.arange(len(pos)), pos])[:, choices]


def pack(rows):
    pairs = [(r["question"], v) for r in rows for v in r["chunks"].values()]
    y = [int(k in r["refs"]) for r in rows for k in r["chunks"]]
    return encode(pairs), torch.tensor(y)


@torch.no_grad()
def predict(model, x):
    model.eval()
    probs = []
    for i in range(0, len(x["input_ids"]), batch_size):
        p = logits(model, {k: v[i : i + batch_size] for k, v in x.items()})
        probs.extend(p.softmax(1)[:, 1].tolist())
    return probs


def evaluate(rows, probs):
    results = []
    pos = 0
    for row in rows:
        chunks = row["chunks"]
        scores = probs[pos : pos + len(chunks)]
        pos += len(chunks)
        refs = [k for k, p in zip(chunks, scores) if p >= 0.5]
        topics = [t for t in TOPICS if t in row["question"]]
        missing = [t for t in topics if not any(t in chunks[k] for k in refs)]
        results.append(
            dict(
                group=row["group"],
                category=row["category"],
                refs=refs,
                answer=compose(chunks, refs, missing),
                scores=[round(p, 4) for p in scores],
                correct=refs == row["refs"] and set(missing) == set(row["missing"]),
            )
        )
    by_type = {
        name: sum(int(r["correct"]) for r in results if r["category"] == name)
        for name in ("整合", "引用", "拒答")
    }
    tp = sum(len(set(a["refs"]) & set(b["refs"])) for a, b in zip(rows, results))
    return dict(
        by_type=by_type,
        exact=sum(by_type.values()),
        precision=round(tp / max(1, sum(len(r["refs"]) for r in results)), 4),
        recall=round(tp / sum(len(r["refs"]) for r in rows), 4),
    ), results


def train():
    build()
    train_rows, valid, test = map(load, ("train", "validation", "test"))
    assert len(set(r["group"] for r in train_rows + valid + test)) == 654
    x, y = pack(train_rows)
    xv, yv = pack(valid)
    model = get_peft_model(
        base_model(),
        LoraConfig(
            r=16,
            lora_alpha=32,
            lora_dropout=0.05,
            target_modules=["query", "value", "key", "dense"],
        ),
    )
    model.print_trainable_parameters()
    opt = torch.optim.AdamW(
        filter(lambda p: p.requires_grad, model.parameters()), lr=0.001
    )
    best = -1
    history = []
    target = ".local/ablation" if ABLATION else "adapter"
    for epoch in range(12 if ABLATION else 6):
        model.train()
        total = 0
        for ids in torch.randperm(len(y)).split(batch_size):
            opt.zero_grad()
            output = logits(model, {k: v[ids] for k, v in x.items()})
            loss = torch.nn.functional.cross_entropy(output, y[ids])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            total += loss.item() * len(ids)
        score = evaluate(valid, predict(model, xv))[0]
        entry = dict(
            epoch=epoch + 1, loss=round(total / len(y), 5), valid_exact=score["exact"]
        )
        history.append(entry)
        print(entry, flush=True)
        if score["exact"] > best:
            best = score["exact"]
            model.save_pretrained(target)
    xt, _ = pack(test)
    baseline, a = evaluate(test, predict(base_model(), xt))
    tuned, b = evaluate(
        test, predict(PeftModel.from_pretrained(base_model(), target), xt)
    )
    report = dict(history=history, baseline=baseline, tuned=tuned)
    Path("ablation.json" if ABLATION else "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
    )
    if ABLATION:
        return
    Path("predictions.jsonl").write_text(
        "".join(
            json.dumps(dict(base=u, tuned=v), ensure_ascii=False) + "\n"
            for u, v in zip(a, b)
        ),
        encoding="utf8",
    )
    print(report)


if __name__ == "__main__":
    train()
