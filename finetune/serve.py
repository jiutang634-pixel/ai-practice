"""Loopback-only inference for the local demonstration. No user data persisted."""

import json
from functools import lru_cache
from http.server import HTTPServer, BaseHTTPRequestHandler

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer
from learn import base_model, encode, predict, tokenizer
from dataset import TOPICS, compose


@lru_cache(2)
def model(tuned):
    m = base_model()
    return (PeftModel.from_pretrained(m, "adapter") if tuned else m).eval()


@lru_cache(1)
def generator():
    tok = AutoTokenizer.from_pretrained(".local/chat", local_files_only=True)
    m = AutoModelForCausalLM.from_pretrained(
        ".local/chat", local_files_only=True, torch_dtype=torch.float32
    )
    return tok, m.eval()


@torch.inference_mode()
def complete(instruction, content):
    tok, m = generator()
    tokens = tok.apply_chat_template(
        [dict(role="system", content=instruction), dict(role="user", content=content)],
        add_generation_prompt=True,
        return_tensors="pt",
    )
    seq = m.generate(
        tokens,
        attention_mask=torch.ones_like(tokens),
        max_new_tokens=96,
        do_sample=False,
    )
    return tok.decode(seq[0, len(tokens[0]) :], skip_special_tokens=True), int(
        seq.numel()
    )


@torch.inference_mode()
def answer(data):
    q, chunks, mode = data["q"], data["chunks"], data["mode"]
    if mode == "qwen":
        text, n = complete(
            "只根据资料简短回答，保留数值与条件。无依据则拒答。",
            "资料：" + json.dumps(chunks, ensure_ascii=False) + "\n问题：" + q,
        )
        return dict(answer=text, tokens=n, refs=list(chunks))
    x = encode([(q, s) for s in chunks.values()])
    scores = predict(model(mode == "lora"), x)
    refs = [k for k, p in zip(chunks, scores) if p >= 0.5]
    missing = [t for t in TOPICS if t in q and not any(t in chunks[k] for k in refs)]
    result = compose(chunks, refs, missing) or "没有找到支持这一问题的依据。"
    return dict(
        answer=result, refs=refs, tokens=int(x["attention_mask"].sum()), scores=scores
    )


@torch.inference_mode()
def vectors(texts):
    enc = tokenizer(
        texts, padding=True, truncation=True, max_length=192, return_tensors="pt"
    )
    h = model(False).bert(**enc).last_hidden_state
    mask = enc.attention_mask.unsqueeze(-1)
    return torch.nn.functional.normalize((h * mask).sum(1), dim=-1).tolist()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size < 1000000:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            if self.path == "/answer":
                result = answer(data)
            elif self.path == "/vectors":
                result = vectors(data["texts"])
            elif self.path == "/trade":
                text, n = complete(
                    "从用户输入中提取原文给出的合同编号、物料名称、吨数、单价和交期。不得编造。",
                    data["text"],
                )
                result = dict(text=text, tokens=n)
            else:
                return self.send_error(404)
            body = json.dumps(result).encode()
        except Exception as e:
            return self.send_error(503, type(e).__name__)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    print("Model service: http://127.0.0.1:8733", flush=True)
    HTTPServer(("127.0.0.1", 8733), Handler).serve_forever()
