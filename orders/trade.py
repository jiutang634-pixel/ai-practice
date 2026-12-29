"""Business tools used by dialogue, OCR, preview and batch imports."""

import re
import io
import zipfile
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from PIL import Image
import numpy as np
from openpyxl import load_workbook

FIELDS = ["合同编号", "物料", "数量", "含税单价", "交期", "送货地址", "外部单号"]
KEYS = ["contract", "material", "qty", "price", "due", "address", "ref"]


def amount(s):
    return Decimal(str(s)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def extract(text, contracts, materials):
    text = text.replace("，", ",").replace("：", ":").replace("O89", "089")
    result = {}
    number = re.search(r"\d{4}\s*[-—]\s*[a-zA-Z]{2}\s*[-—]\s*\d{3}", text)
    if number:
        result["contract"] = re.sub(r"\s+", "", number[0]).replace("—", "-").upper()
    else:
        matches = [k for k, c in contracts.items() if k in text or c["project"] in text]
        if len(matches) == 1:
            result["contract"] = matches[0]
    matched = [
        k
        for k, m in materials.items()
        if any(
            alias and alias.upper() in text.upper()
            for alias in [k, m["name"]] + m["aliases"].split(",")
        )
    ]
    if matched:
        result["material"] = matched[0] if len(matched) == 1 else ""
    specs = {
        "qty": r"(-?\d+(?:\.\d+)?)\s*(?:吨|[Tt]\b)",
        "price": r"(?:单价|每吨|价格|改价|吨价)\s*[:为改成到]*\s*(-?\d+(?:\.\d+)?)",
        "address": r"(?:送到|运至|地址[:为]?|送往)\s*([^,。\n]{1,60})",
        "ref": r"外部单号[: ]*([\w-]+)",
    }
    for k, pat in specs.items():
        m = re.search(pat, text)
        if m:
            result[k] = m[1]
    if "price" not in result:
        price = re.search(r"(\d+(?:\.\d+)?)\s*元[/每]吨", text) or re.fullmatch(
            r"\s*(\d+(?:\.\d+)?)\s*元?\s*", text
        )
        if price:
            result["price"] = price[1]
    total = re.search(r"金额[:为 ]*(\d+(?:\.\d+)?)\s*(万?)", text)
    if total:
        result["total"] = str(Decimal(total[1]) * (10000 if total[2] else 1))
    match = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})(?!\d)", text)
    if match:
        result["due"] = "%04d-%02d-%02d" % tuple(map(int, match.groups()))
    for label, delta in [("今天", 0), ("明天", 1), ("后天", 2)]:
        if label in text:
            result["due"] = (date.today() + timedelta(days=delta)).isoformat()
    return result


def preview(fields, contracts, materials):
    d = {k: str(fields.get(k, "")).strip() for k in KEYS}
    c = contracts.get(d["contract"])
    matches = [
        k
        for k, v in materials.items()
        if d["material"]
        and d["material"].lower()
        in [s.strip().lower() for s in [k, v["name"]] + v["aliases"].split(",")]
    ]
    if len(matches) == 1:
        d["material"] = matches[0]
    m = materials.get(d["material"])
    errors = {}
    if not c:
        errors["contract"] = "请确认合同编号"
    elif not d["address"]:
        d["address"] = c["address"]
    if not m:
        errors["material"] = "请确认物料及规格"
    for key, label in [("qty", "吨数"), ("price", "含税单价")]:
        if not re.fullmatch(r"\d{1,8}(\.\d{1,2})?", d[key]) or Decimal(d[key]) <= 0:
            errors[key] = "请补充有效" + label + "（最多两位小数）"
    try:
        if date.fromisoformat(d["due"]) < date.today():
            errors["due"] = "交期已过"
    except ValueError:
        errors["due"] = "请指定交期"
    money = Decimal(0)
    if not ("qty" in errors or "price" in errors):
        money = amount(Decimal(d["qty"]) * Decimal(d["price"]))
        if money <= 0:
            errors["price"] = "总额必须至少 0.01 元"
    over = False
    if c:
        if d["due"] > c["expiry"]:
            errors["due"] = "超出合同有效期"
        if d["material"] and d["material"] != c["sku"]:
            errors["material"] = "物料与合同不符"
        remaining = amount(c["limit"]) - amount(c["used"])
        over = money > remaining or c["count"] >= c["max_count"]
    return dict(
        fields=d,
        master=c,
        item=m,
        errors=errors,
        amount=str(money),
        over=over,
        remaining=str(remaining) if c else None,
        steps=["合同查询", "物料标准化", "额度试算"],
        message="；".join(errors.values())
        or ("超额，需填写复核说明并提交特批" if over else "请核对预览后确认提交"),
    )


def excel(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > 20_000_000:
            raise ValueError
    ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
    if (ws.max_row or 0) > 201:
        raise ValueError
    rows = list(ws.iter_rows(max_col=7, values_only=True))
    if not rows or list(rows[0]) != FIELDS:
        raise ValueError
    return [
        {
            k: ("" if v is None else str(v).split(" ")[0] if k == "due" else str(v))
            for k, v in zip(KEYS, row)
        }
        for row in rows[1:]
        if any(row)
    ]


@lru_cache(1)
def reader():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def recognize(data):
    im = Image.open(io.BytesIO(data))
    if im.width * im.height > 12_000_000:
        raise ValueError
    im.thumbnail((1600, 1600))
    results, _ = reader()(np.array(im.convert("RGB"))[:, :, ::-1].copy())
    if not results:
        raise ValueError
    return "\n".join(r[1] for r in results), round(min(r[2] for r in results), 3)
