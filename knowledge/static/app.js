const $ = s => document.querySelector(s)
const esc = v => String(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const content = $('#content'), modal = $('dialog')
let me, thread, timer
function notify(message) {
  $('#notice').textContent = message
  $('#notice').hidden = false
  clearTimeout(timer)
  timer = setTimeout(()=>$('#notice').hidden=true,4500)
}
window.onunhandledrejection = e => notify(e.reason.message)
async function api(path, body, method, stream=false) {
  const form = body instanceof FormData
  const response = await fetch('/api/'+path,{
    method:method || (body?'POST':'GET'),
    headers:form?{}:{'Content-Type':'application/json'},
    body:form?body:JSON.stringify(body)
  })
  if(!response.ok){
    const data=await response.json()
    throw Error(typeof data.detail==='string'?data.detail:'请检查输入内容')
  }
  return stream?response:response.json()
}
async function start() {
  try {me=await api('me')} catch {
    content.innerHTML = '<form class="card login"><small>北辰商贸 / 本地体验</small><h1>登录钢贸知识台</h1><p class="muted">使用不同身份，验证同一份资料的访问范围。</p><label>演示身份<select id="user"><option value="lin">林晓 · 销售部员工</option><option value="zhou">周宁 · 人力部员工</option><option value="chen">陈远 · 管理层</option><option value="admin">知识管理员</option></select></label><label>演示口令<input type="password" id="password" required placeholder="默认 demo123"></label><small>仅供本地合成数据演示，默认口令 demo123</small><button>进入工作台 →</button></form>'
    $('form').onsubmit=async e=>{
      e.preventDefault()
      await api('login',{user:$('#user').value,password:$('#password').value})
      location.reload()
    }
    return
  }
  $('#badge').textContent=me.model?'● 模型接口已配置':'● 本地检索 · 原文摘录'
  $('#foot').innerHTML=esc(me.name)+' · '+esc(me.dept)+'<button id="exit">切换账号 ↗</button>'
  $('#exit').onclick=async()=>{await api('logout',{});location.reload()}
  const pages=[['问答工作台',chat]]
  if(me.role==='管理员') pages.push(['知识管理',library],['运营与审核',stats])
  pages.forEach(([title,fn],i)=>{
    const btn=document.createElement('button')
    btn.textContent='0'+(i+1)+'　'+title
    btn.onclick=()=>{
      document.querySelectorAll('nav button').forEach(b=>b.classList.remove('active'))
      btn.classList.add('active')
      $('#heading').textContent=title
      fn()
    }
    $('nav').append(btn)
  })
  $('nav button').click()
}
function promptButton(q) {
  const b=document.createElement('button')
  b.className='light'
  b.textContent=q
  b.onclick=()=>{$('#question').value=q;$('#question').focus()}
  return b
}
async function recent(){
  const rows=await api('history')
  if(!$('#history'))return
  $('#history').replaceChildren(...Array.from(new Set(rows.map(r=>r.q))).slice(0,6).map(promptButton))
  if(!rows.length)$('#history').textContent='暂无提问'
}
function chat() {
  thread=crypto.randomUUID()
  content.innerHTML='<div class="grid"><div><div class="card hero"><small>知识检索　/　北辰商贸</small><h1>今天想查哪项制度？</h1><p>回答只使用你有权访问的资料。展开来源，可核对原文。</p></div><div id="messages"></div><form class="card"><textarea id="question" placeholder="输入制度名称或业务问题…" rows="2" maxlength="300" required></textarea><div class="row"><small>Enter 发送 · Shift + Enter 换行</small><button id="ask">发送 ↑</button></div></form></div><div><div class="card"><div class="row"><h2>试着提问</h2></div><div id="examples"></div><hr><h2>最近提问</h2><div id="history" class="muted"></div><hr><button class="light" id="new">＋ 新会话</button></div></div></div>'
  ;['差旅住宿标准是多少？','高管薪酬上限是多少？','普通客户账期多久？','住宾馆能报多少？','海外仓保险费率？'].forEach(q=>$('#examples').append(promptButton(q)))
  $('#new').onclick=chat
  $('#question').onkeydown=e=>{
    if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('#ask').click()}
  }
  $('form').onsubmit=ask
  recent()
}
async function ask(e){
  e.preventDefault()
  const q=$('#question').value.trim(), button=$('#ask')
  if(!q||button.disabled)return
  $('#question').value=''
  button.disabled=true
  const block=document.createElement('div')
  block.innerHTML='<div class="q">'+esc(q)+'</div><div class="card"><div class="answer">正在核对资料…</div><div class="sources"></div></div>'
  $('#messages').append(block)
  const answer=block.querySelector('.answer'), sources=block.querySelector('.sources')
  try{
    const res=await api('chat',{question:q,thread},'POST',true)
    const reader=res.body.pipeThrough(new TextDecoderStream()).getReader()
    let buf=''
    answer.textContent=''
    while(true){
      const {done,value}=await reader.read()
      if(done)break
      buf+=value
      const events=buf.split('\n\n')
      buf=events.pop()
      for(const line of events){
        const item=JSON.parse(line.slice(6))
        if(item.text) answer.textContent+=item.text
        else {
          sources.innerHTML='<p><span class="tag">'+esc(item.mode)+'</span> <small>'+esc(item.steps.join(' → '))+' · '+item.ms+' ms</small></p>'
          for(const r of item.sources){
            sources.innerHTML+='<details><summary>来源 #'+r.id+'　'+esc(r.title)+' / '+esc(r.section)+'</summary>'+esc(r.body)+'</details>'
          }
        }
      }
    }
    recent()
  }catch(err){answer.textContent=err.message}
  finally{button.disabled=false;button.scrollIntoView({block:'nearest'})}
}
const grants=g=>g==='global'?'全员':g.replace('dept:','部门 · ').replace('role:','角色 · ').replace('user:','用户 · ')
async function library(){
  const rows=await api('units')
  content.innerHTML='<div class="row"><h1>知识单元 · '+rows.length+'</h1><button id="create">＋ 新建单元</button></div><form class="card"><b>批量导入</b><p class="muted">Markdown / TXT / DOCX / PDF　每份最多 5 MB。导入后默认无人可查，请编辑授权。</p><input type="file" name="files" multiple required accept=".pdf,.txt,.md,.docx"><button>解析并导入</button></form><div id="rows"></div>'
  $('#create').onclick=()=>edit()
  $('form').onsubmit=async e=>{
    e.preventDefault()
    const btn=e.target.querySelector('button')
    btn.disabled=true;btn.textContent='正在解析…'
    try{
      const results=await api('import',new FormData(e.target))
      await library()
      notify(results.map(r=>r.name+' · '+(r.error||r.count+' 个片段')).join(' / '))
    }finally{btn.disabled=false;btn.textContent='解析并导入'}
  }
  for(const r of rows){
    const item=document.createElement('div')
    item.className='card'
    item.innerHTML='<div class="row"><b>#'+r.id+'　'+esc(r.title)+' / '+esc(r.section)+'</b><button class="light">编辑与授权</button></div><p>'+esc(r.body.slice(0,200))+'</p><span class="tag">'+(r.active?'启用':'停用')+'</span>　'+esc(r.grants.map(grants).join('　')||'未授权')
    item.querySelector('button').onclick=()=>edit(r)
    $('#rows').append(item)
  }
}
function edit(r={id:0,title:'',section:'正文',body:'',grants:[],active:true}){
  modal.innerHTML='<form><h2>知识单元与访问范围</h2><label>标题<input name="title" required maxlength="160"></label><label>章节<input name="section" required maxlength="120"></label><label>正文<textarea name="body" rows="4" required maxlength="5000"></textarea></label><label><input name="active" type="checkbox"> 启用</label><p>满足任一条件可读，留空则无人可查</p>'+me.grants.map(g=>'<label><input type="checkbox" name="grants" value="'+esc(g)+'" '+(r.grants.includes(g)?'checked':'')+'> '+esc(grants(g))+'</label>').join('')+'<hr><div class="row"><button type="button" class="light">取消</button>'+(r.id?'<button type="button" class="danger">删除</button>':'')+'<button>保存</button></div><small id="error"></small></form>'
  const form=modal.querySelector('form')
  for(const n of ['title','section','body'])form.elements[n].value=r[n]
  form.elements.active.checked=r.active
  modal.querySelector('.light').onclick=()=>modal.close()
  if(r.id)modal.querySelector('.danger').onclick=async()=>{
    if(confirm('删除此单元并清空已发布 FAQ 缓存？')){
      await api('units/'+r.id,undefined,'DELETE')
      modal.close();library()
    }
  }
  form.onsubmit=async e=>{
    e.preventDefault()
    const data=new FormData(form)
    try{
      await api('units/'+r.id,{...Object.fromEntries(data),active:data.has('active'),grants:data.getAll('grants')},'PUT')
      modal.close();library();notify('保存成功，已清空旧 FAQ 缓存')
    }catch(err){$('#error').textContent=err.message}
  }
  modal.showModal()
}
async function stats(){
  const s=await api('stats')
  const list=rows=>rows.map(([q,n])=>'<div class="row"><span>'+esc(q)+'</span><b>'+n+' 次</b></div>').join('')||'暂无记录'
  const cards=[['提问 PV',s.pv],['用户 UV',s.uv],['启用单元',s.units],['平均耗时',s.latency+' ms'],['Token',s.tokens??'未上报']]
  content.innerHTML='<h1>运营概览</h1><div class="metrics">'+cards.map(([k,v])=>'<div class="card"><small>'+k+'</small><b>'+esc(v)+'</b></div>').join('')+'</div><div class="card"><h2>高频提问</h2>'+list(s.top)+'<hr><h2>热门知识单元</h2>'+list(s.hot.map(([i,n])=>['单元 #'+i,n]))+'</div><div class="card"><h2>知识缺口</h2>'+list(s.gaps)+'</div><div class="card" id="faq"><h2>FAQ 审核</h2><small>相同规范问法有两次完整命中后可编辑发布。清空答案后保存可下架。</small></div><div class="card"><h2>最近审计</h2>'+s.recent.map(r=>'<details><summary>'+esc(r.q)+' · '+esc(r.mode)+'</summary>'+esc(r.created+' UTC / '+r.uid+' / '+r.ms+' ms / 候选 '+r.candidates+' / 引用 '+r.refs+' / 拦截 '+r.blocked)+'</details>').join('')+'</div>'
  for(const f of s.faq){
    const div=document.createElement('div')
    div.innerHTML='<hr><b>'+esc(f.q)+' · '+f.count+' 次</b><textarea placeholder="请核实来源后填写标准答案">'+esc(f.answer||'')+'</textarea><button>'+(f.answer?'更新或下架':'审核发布')+'</button>'
    div.querySelector('button').onclick=async()=>{
      await api('faq/'+f.id,{answer:div.querySelector('textarea').value},'PUT')
      await stats();notify('已更新')
    }
    $('#faq').append(div)
  }
}
start()
