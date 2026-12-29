import hashlib
from pathlib import Path
import subprocess

base = Path(".local/base")
base.mkdir(parents=True, exist_ok=True)
for name, expected in {
    "pytorch_model.bin": "194E5ADF1875070804FB6117EB52F66BE1FBCFB6A0F04C885E1F85F707EA423C",
    "config.json": "609DC78E1E2B5D4AAAAACACB7C1A18B2FE33F33ABCE38631FF48918E647DA3D5",
    "vocab.txt": "F7863B040BAE29AC474065729355252248C92D41141C1E09FBF21DD3E593A238",
}.items():
    p = base / name
    if not p.exists():
        url = (
            "https://huggingface.co/uer/chinese_roberta_L-2_H-128/resolve/151f4204cbb5784c4126a89a94ef0bb044273ac0/"
            + name
        )
        subprocess.run(["curl", "-fLsS", "--retry", "3", url, "-o", str(p)], check=True)
    if hashlib.sha256(p.read_bytes()).hexdigest().upper() != expected:
        raise ValueError(f"Checksum mismatch: {name}")
print("Verified base model")
