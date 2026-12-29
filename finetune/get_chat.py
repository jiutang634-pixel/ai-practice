from pathlib import Path
import subprocess
import hashlib

root = Path(".local/chat")
root.mkdir(parents=True, exist_ok=True)
for file in [
    "model.safetensors",
    "config.json",
    "generation_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "merges.txt",
    "vocab.json",
    "LICENSE",
]:
    path = root / file
    if path.exists():
        if file == "model.safetensors":
            with path.open("rb") as src:
                if (
                    hashlib.file_digest(src, "sha256").hexdigest()
                    != "fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe"
                ):
                    raise ValueError("Model hash mismatch")
        continue
    url = (
        "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/resolve/7ae557604adf67be50417f59c2c2f167def9a775/"
        + file
    )
    subprocess.run(
        [
            "curl",
            "-fLsS",
            "--retry",
            "2",
            "--max-time",
            "460",
            "-o",
            str(path) + ".part",
            url,
        ],
        check=True,
    )
    temp = Path(str(path) + ".part")
    if file == "model.safetensors":
        with temp.open("rb") as src:
            if (
                hashlib.file_digest(src, "sha256").hexdigest()
                != "fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe"
            ):
                raise ValueError("Model hash mismatch")
    temp.rename(path)
    print(file, flush=True)
