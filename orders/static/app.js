const $ = (s) => document.querySelector(s),
  dialog = $("dialog");
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const labels = {
  contract: "合同编号",
  material: "物料编码或别名",
  qty: "数量 · 吨",
  price: "含税单价 · 元/吨",
  due: "交期",
  address: "送货地址",
  ref: "外部单号（选填）",
};
const money = (s) =>
  Number(s || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2 });
let state,
  draft = {},
  timer,
  seq = 0;
async function api(path, data, method) {
  const form = data instanceof FormData;
  const r = await fetch("/api/" + path, {
    method: method || (data ? "POST" : "GET"),
    body: form ? data : JSON.stringify(data),
    headers: form ? {} : { "Content-Type": "application/json" },
  });
  const value = await r.json();
  if (!r.ok) throw Error(value.detail || "请求失败");
  return value;
}
function note(s) {
  $("#note").textContent = s;
  $("#note").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => ($("#note").hidden = true), 4200);
}
window.onunhandledrejection = (e) => note(e.reason.message);
const fields = () =>
  Object.fromEntries(Object.keys(labels).map((k) => [k, $("#f" + k).value]));
function makeFields(d) {
  $("#fields").innerHTML = Object.entries(labels)
    .map(
      ([k, l]) =>
        "<label>" +
        l +
        '<input id="f' +
        k +
        '" value="' +
        esc(d[k]) +
        '" ' +
        (k === "due" ? 'type="date"' : "") +
        "></label>",
    )
    .join("");
  $("#fields").oninput = () => refresh(false);
}
function paint(d, replace = true) {
  if (replace) makeFields(d.fields);
  const c = d.master;
  $("#cards").innerHTML = [
    ["累计已下单", c?.count ?? "—"],
    ["累计金额", money(c?.used)],
    ["可下单数", c ? c.max_count - c.count : "—"],
    ["剩余额度", money(d.remaining)],
  ]
    .map(([k, v]) => "<div>" + k + "<b>" + v + "</b></div>")
    .join("");
  $("#warning").textContent = d.message;
  $("#warning").className = d.over || Object.keys(d.errors).length ? "bad" : "";
  for (const k in labels) $("#f" + k).className = d.errors[k] ? "bad" : "";
  $("#basic").textContent = c
    ? [
        c.kind,
        c.name,
        c.project,
        c.contact,
        "总额 " + money(c.limit),
        "有效至 " + c.expiry,
        state.user.name,
        state.user.dept,
        "国内传统贸易 / 直发",
      ].join(" · ")
    : "输入合同号后自动关联合同主数据";
  $("#amount").textContent =
    (d.item?.name || "物料待确认") +
    "　" +
    d.fields.qty +
    " 吨 × " +
    d.fields.price +
    " 元　合计 ¥ " +
    money(d.amount);
  $("#submit").disabled = !!Object.keys(d.errors).length;
}
async function refresh(replace = true, text = "") {
  const id = ++seq;
  const d = await api("preview", {
    fields: fields(),
    text,
    ai: $("#ai").checked,
  });
  if (id !== seq) return;
  paint(d, replace);
  if (text) {
    $("#chat").insertAdjacentHTML(
      "beforeend",
      "<p>" +
        esc(text) +
        "<br><b>" +
        esc(d.message) +
        "</b><br><small>" +
        d.steps.join(" → ") +
        "</small></p>",
    );
    if (d.suggestion)
      $("#chat").insertAdjacentHTML(
        "beforeend",
        "<p>模型建议 · " + esc(d.suggestion) + "</p>",
      );
    $("#chat").scrollTop = $("#chat").scrollHeight;
  }
}
function reset(d = {}) {
  draft = d;
  $("#chat").replaceChildren();
  $("#recognition").replaceChildren();
  $("#batch").replaceChildren();
  $("#stage").textContent = d.id ? "草稿 v" + d.v : "新草稿";
  $("#text").value = "";
  $("#reason").value = "";
  $("#upload").value = "";
  makeFields(d.fields || {});
  return refresh();
}
function openPanel(full) {
  $("#assistant").hidden = false;
  $("#assistant").classList.toggle("full", full);
  $("#size").textContent = full ? "悬浮窗 ↙" : "全屏 ↗";
  if (!$("#fcontract")) reset();
}
$("#fresh").onclick = () => reset();
$("#size").onclick = () =>
  openPanel(!$("#assistant").classList.contains("full"));
$("#close").onclick = () => ($("#assistant").hidden = true);
$("#example").onclick = () =>
  ($("#text").value =
    "给中建八局科技城项目下200吨HRB400E螺纹钢，走2026-WZ-089合同，后天送到一号工地");
$("#buy").onclick = () =>
  ($("#text").value =
    "新港项目 2026-CG-012 采购42.5水泥500吨，金额22万元，明天送到二号仓");
$("#send").onclick = async () => {
  await refresh(true, $("#text").value);
  $("#text").value = "";
};
async function persist() {
  const d = await api("draft", {
    id: draft.id,
    v: draft.v,
    fields: fields(),
    text: $("#chat").innerText,
  });
  draft = d;
  paint(d);
  $("#stage").textContent = "草稿 v" + d.v;
  return d;
}
$("#save").onclick = async () => {
  await persist();
  await load();
  note("已暂存，可从列表继续");
};
$("#submit").onclick = async () => {
  const b = $("#submit");
  if (b.dataset.busy) return;
  b.dataset.busy = "1";
  try {
    const d = await persist();
    if (Object.keys(d.errors).length) throw Error(d.message);
    if (!confirm(d.message + "。确认提交 ¥ " + money(d.amount) + "？")) return;
    const r = await api("submit", {
      id: d.id,
      v: d.v,
      reason: $("#reason").value,
      confirm: true,
    });
    await load();
    await reset();
    $("#assistant").hidden = true;
    note("单据 " + r.no + " · " + (r.status || "已存在"));
  } finally {
    delete b.dataset.busy;
  }
};
$("#upload").onchange = async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  $("#recognition").textContent = "解析中…";
  try {
    const d = await api("import", form);
    if (d.rows) {
      $("#recognition").textContent =
        "已解析 " + d.rows.length + " 行，请在预览下方核对";
      return batch(d.rows);
    }
    $("#recognition").innerHTML =
      "<p>" +
      esc(d.text) +
      "<br>最低识别置信度 " +
      d.confidence +
      '，请核实数量和单价</p><button id="apply">应用到新草稿</button>';
    $("#apply").onclick = () => {
      draft = {};
      $("#stage").textContent = "图片草稿";
      $("#reason").value = "";
      $("#chat").replaceChildren();
      paint(d.doc);
    };
  } catch (err) {
    $("#recognition").textContent = err.message;
  }
};
function batch(rows) {
  $("#batch").innerHTML =
    "<hr><h3>批量提单 · " +
    rows.length +
    ' 行</h3><button id="multi" class="primary">核验并提交有效行</button>';
  const tasks = rows.map((d, i) => {
    const el = document.createElement("details");
    el.innerHTML =
      '<summary></summary><div class="cols">' +
      Object.entries(labels)
        .map(
          ([k, l]) =>
            "<label>" +
            l +
            '<input name="' +
            k +
            '" value="' +
            esc(d.fields[k]) +
            '"></label>',
        )
        .join("") +
      "</div>";
    $("#batch").append(el);
    const status = el.querySelector("summary");
    const read = () =>
      Object.fromEntries(
        [...el.querySelectorAll("input")].map((input) => [
          input.name,
          input.value,
        ]),
      );
    function show(x) {
      status.textContent =
        "第 " + (i + 1) + " 行 · " + x.fields.material + " · " + x.message;
      status.className = x.over || Object.keys(x.errors).length ? "bad" : "";
    }
    show(d);
    el.onchange = async () => show(await api("preview", { fields: read() }));
    return async () => {
      try {
        const x = await api("preview", { fields: read() });
        if (!x.fields.ref || x.over || Object.keys(x.errors).length)
          throw Error("请检查单号、必填项或额度，超额请单独复核");
        const s = await api("draft", { fields: x.fields });
        const r = await api("submit", { id: s.id, v: s.v, confirm: true });
        status.className = "";
        status.textContent = (r.duplicate ? "已存在 " : "已提交 ") + r.no;
      } catch (err) {
        status.className = "bad";
        status.textContent = "第 " + (i + 1) + " 行 · " + err.message;
      }
    };
  });
  $("#multi").onclick = async (e) => {
    if (!confirm("确认提交已核对的有效行？")) return;
    const b = e.target;
    b.disabled = true;
    try {
      for (let i = 0; i < tasks.length; i += 4)
        await Promise.all(tasks.slice(i, i + 4).map((fn) => fn()));
      await load();
    } finally {
      b.disabled = false;
    }
  };
  $("#batch").scrollIntoView();
}
function detail(r) {
  const d = r.doc;
  const pairs = {
    状态: r.status,
    业务: d.business,
    客户: d.master.name,
    项目: d.master.project,
    经办: d.operator + " · " + d.department,
    创建: d.created,
    合同: d.fields.contract,
    地址: d.fields.address,
    交期: d.fields.due,
    物料: d.item.name,
    编码: d.fields.material,
    数量: d.fields.qty + " 吨",
    单价: d.fields.price,
    金额: money(d.amount),
    复核说明: d.reason,
    草稿号: d.draft,
  };
  dialog.innerHTML =
    '<button id="back">返回列表</button><h3>' +
    esc(r.no) +
    "</h3>" +
    Object.entries(pairs)
      .map(([k, v]) => '<div class="row"><b>' + k + "</b>" + esc(v) + "</div>")
      .join("");
  $("#back").onclick = () => dialog.close();
  if (state.user.role === "审批" && ["已提交", "待特批"].includes(r.status)) {
    for (const action of ["通过", "退回", "驳回"]) {
      const b = document.createElement("button");
      b.textContent = action;
      dialog.append(b);
      b.onclick = async () => {
        const reason = prompt("确认" + action + "？可填写备注");
        if (reason === null) return;
        dialog.close();
        await api("review", { no: r.no, action, reason });
        await load();
      };
    }
  }
  dialog.showModal();
}
async function load() {
  state = await api("state");
  const u = state.user;
  $("#identity").innerHTML =
    esc(u.name + " · " + u.dept) + '　<button id="exit">切换身份</button>';
  $("#exit").onclick = async () => {
    await api("logout", {});
    location.reload();
  };
  $("#board").innerHTML =
    '<div class="flex"><h1>订单台账</h1>' +
    (u.role === "经办"
      ? '<div><button id="float">悬浮提单</button> <button class="primary" id="launch">＋ 全屏提单</button></div>'
      : "") +
    '</div><div class="card"><input id="filter" placeholder="搜索订单编号、合同、销售 / 采购、状态"><div id="list"></div></div><h3>合同履约</h3><div class="card" id="contracts"></div>';
  $("#filter").oninput = () => {
    const list = $("#list");
    list.replaceChildren();
    for (const r of state.orders.filter((r) =>
      JSON.stringify(r).includes($("#filter").value),
    )) {
      const row = document.createElement("div");
      row.className = "row";
      row.innerHTML =
        "<b>" +
        esc(r.no) +
        "</b>" +
        esc(r.doc.master.kind + " · " + r.doc.fields.contract) +
        "　¥ " +
        money(r.doc.amount) +
        "<span>" +
        esc(r.status) +
        "</span><button>查看详情</button>";
      row.querySelector("button").onclick = () => detail(r);
      list.append(row);
    }
    if (!list.children.length) list.textContent = "暂无匹配订单";
  };
  $("#filter").oninput();
  for (const [k, c] of Object.entries(state.contracts)) {
    const row = document.createElement("div");
    row.className = "row";
    row.innerHTML =
      "<b>" +
      esc(k + "　" + c.project) +
      "</b>" +
      esc(c.kind) +
      "　剩余 " +
      (c.max_count - c.count) +
      " 单 · ¥ " +
      money(c.limit - c.used);
    $("#contracts").append(row);
    if (u.role === "管理") {
      row.insertAdjacentHTML(
        "beforeend",
        '<input aria-label="总额度" value="' +
          esc(c.limit) +
          '"><input aria-label="单数" value="' +
          c.max_count +
          '"><button>更新总额和单数</button>',
      );
      row.querySelector("button").onclick = async () => {
        const [a, b] = row.querySelectorAll("input");
        await api(
          "master",
          { kind: "contract", key: k, limit: a.value, max_count: b.value },
          "PUT",
        );
        await load();
      };
    }
  }
  if (u.role === "管理") {
    for (const [k, m] of Object.entries(state.materials)) {
      const row = document.createElement("div");
      row.className = "row";
      row.innerHTML =
        "<b>" +
        esc(m.name) +
        '</b><input value="' +
        esc(m.aliases) +
        '"><button>更新别名</button>';
      $("#contracts").append(row);
      row.querySelector("button").onclick = async () => {
        await api(
          "master",
          {
            kind: "material",
            key: k,
            aliases: row.querySelector("input").value,
          },
          "PUT",
        );
        await load();
      };
    }
    $("#board").insertAdjacentHTML(
      "beforeend",
      '<h3>审计流水 · UTC</h3><div class="card">' +
        state.logs
          .map(
            (r) =>
              "<p>" +
              esc([r.ts, r.uid, r.event, r.object, r.note].join(" · ")) +
              "</p>",
          )
          .join("") +
        "</div>",
    );
  }
  if (u.role === "经办") {
    $("#launch").onclick = () => openPanel(true);
    $("#float").onclick = () => openPanel(false);
    $("#saved").replaceChildren();
    for (const d of state.drafts) {
      const b = document.createElement("button");
      b.textContent =
        (d.fields.contract || "未指定") + " · " + d.id.slice(0, 6) + " v" + d.v;
      b.onclick = () => reset(d);
      $("#saved").append(b);
    }
  }
}
load().catch(() => {
  $("#board").innerHTML =
    '<form class="card login"><h1>进入订单中心</h1><select id="uid"><option value="lin">林晓 · 华东经办</option><option value="zhou">周宁 · 华南经办</option><option value="audit">陈远 · 华东审批</option><option value="admin">系统管理员</option></select><input id="pwd" type="password" required placeholder="演示口令 demo123"><button class="primary">进入工作台 →</button></form>';
  $("form").onsubmit = async (e) => {
    e.preventDefault();
    await api("login", { uid: $("#uid").value, password: $("#pwd").value });
    await load();
  };
});
