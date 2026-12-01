"use strict";
const $ = selector => document.querySelector(selector);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const icon = name => '<svg class="ico" viewBox="0 0 20 20" aria-hidden="true"><path d="'+(iconPaths[name]||iconPaths.page)+'"/></svg>';
const act = (name, text, cls="btn", symbol="") => '<button class="'+cls+'" data-do="'+name+'">'+(symbol?icon(symbol):'')+esc(text)+'</button>';
const iconButton = (name, label, symbol) => '<button class="ic" aria-label="'+esc(label)+'" title="'+esc(label)+'" data-do="'+name+'">'+icon(symbol)+'</button>';
const uid = () => crypto.randomUUID();
const key = "easyread-folder-review-1";
const examples = {
  attn:{title:"Attention Is All You Need",author:"Vaswani 等 · 2017",url:"https://arxiv.org/abs/1706.03762",section:"3.2.1　Scaled Dot-Product Attention",body:"先用查询向量与键向量的点积计算分数，再除以键向量维度的平方根。经过 softmax 后，用这些权重对值向量求加权和。",prompt:"读这一节时，可以把每个查询理解为一个问题。先看它如何给各个键打分，再看这些分数怎样改变最后取回的信息。"},
  flash:{title:"FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness",author:"Dao 等 · 2022",url:"https://arxiv.org/abs/2205.14135",section:"阅读提纲",body:"阅读时分别记录两件事：注意力计算的数学定义，以及中间结果在不同存储层之间的移动。对照算法图，标出哪些中间结果需要写回。"},
  bert:{title:"BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",author:"Devlin 等 · 2018",url:"https://arxiv.org/abs/1810.04805",section:"阅读提纲",body:"先看预训练任务，再看同一个编码器如何接到下游任务。阅读时记下两个阶段分别能看到哪些上下文。"},
  swe:{title:"SWE-bench: Can Language Models Resolve Real-World GitHub Issues?",author:"Jimenez 等 · 2023",url:"https://arxiv.org/abs/2310.06770",section:"阅读提纲",body:"从一个实例入手，沿着问题描述、代码仓库和测试结果，记录评测如何判断一次修复成功。"}
};
function seed(){
  return {papers:Object.fromEntries(Object.entries(examples).map(([id,v])=>[id,{id,title:v.title,author:v.author}])),projects:[
    {id:"attention",name:"Attention",description:"准备组会，梳理自注意力的计算过程与长序列的显存开销。",papers:["attn","flash","bert"],recent:"attn",chats:[{id:"why",title:"为什么点积后要除以 √dₖ？",answer:"当查询和键的分量相互独立、均值为零且方差为一时，点积的方差随维度增长。除以 √dₖ 可以把分数拉回较稳定的范围，让 softmax 不易过早饱和。",paper:"attn"}],notes:[{id:"note",title:"组会要对比的两个问题",text:"先讲注意力分数如何计算，再讲 FlashAttention 怎样减少中间矩阵的读写。",paper:"flash"}]},
    {id:"agents",name:"智能体评测",description:"整理能够复现的评测任务。",papers:["swe"],recent:null,chats:[],notes:[]},
    {id:"journal",name:"组会选读",description:"下次组会一起读的论文。",papers:["attn"],recent:null,chats:[],notes:[]},
    {id:"folder-review",name:"文件夹试用",description:"",papers:[],recent:null,chats:[],notes:[]}
  ]};
}
let db;
try { db=JSON.parse(localStorage.getItem(key))||seed(); } catch { db=seed(); }
let view={project:"attention",tab:"论文",kind:"home",id:null}, timer, pdfURL=null, search="";
const requestedProject=new URLSearchParams(location.search).get("project");
if(db.projects.some(p=>p.id===requestedProject))view.project=requestedProject;
const project=()=>db.projects.find(p=>p.id===view.project);
const stash=()=>localStorage.setItem(key,JSON.stringify(db));
const info=msg=>{const n=$("#notice");n.textContent=msg;n.hidden=false;clearTimeout(timer);timer=setTimeout(()=>n.hidden=true,3400);};
function go(id,tab="论文",kind="home",item=null) {
  if(pdfURL){URL.revokeObjectURL(pdfURL);pdfURL=null;}
  view={project:id,tab,kind,id:item};search="";closeNav();render();window.scrollTo(0,0);
}
function closeNav() {document.body.classList.remove("nav-open");$("#scrim").hidden=true;$("#side").inert=matchMedia("(max-width:650px)").matches;}
const media=matchMedia("(max-width:650px)");media.addEventListener("change",closeNav);
function nav(id,label,n,symbol) {
  return '<button class="nav '+(view.project===id?'on':'')+'" data-do="'+(id?'project:'+id:'library')+'"'+(view.project===id?' aria-current="page"':'')+'>'+icon(symbol)+'<span>'+esc(label)+'</span><small>'+n+'</small></button>';
}
function render(){
  const p=project(),all=Object.values(db.papers);
  $("#side").innerHTML='<div class="brand"><img src="/web/favicon.svg" alt=""><span>Easy<b>Read</b></span></div>'+nav(null,"全部论文",all.length,"book")+'<div class="navlabel">项目'+iconButton("new","新建项目","plus")+'</div>'+db.projects.map(p=>nav(p.id,p.name,p.papers.length,"folder")).join("")+'<div class="foot">'+icon("panel")+'独立测试库</div>';
  const parent=p?p.name:"全部论文",sub=view.kind==="paper"?"阅读":view.kind==="chat"?"项目讨论":view.kind==="note"?"项目笔记":"";
  $("#bar").innerHTML='<button id="mobileMenu" class="ic" aria-label="打开导航" data-do="menu">'+icon("menu")+'</button><div class="crumb">'+icon(p?"folder":"book")+(p?'<span>项目</span><span>/</span>':'')+(sub?'<button data-do="back">'+esc(parent)+'</button><span>/</span><strong>'+sub+'</strong>':'<strong>'+esc(parent)+'</strong>')+'</div>';
  if(view.kind==="paper")return renderPaper();
  if(view.kind==="chat"||view.kind==="note")return renderEntry();
  const heading='<div class="heading"><div><h1>'+esc(parent)+'</h1>'+(p&&p.description?'<p class="desc">'+esc(p.description)+'</p>':'')+'</div><div class="actions">'+act("add","添加论文","primary","plus")+(p?iconButton("settings","项目设置","gear"):'')+'</div></div>';
  const recent=p?.recent&&db.papers[p.recent];
  const resume=recent&&view.tab==="论文"?'<button class="resume" data-do="paper:'+esc(recent.id)+'">'+(recent.id==="attn"?'<img class="paper-thumb" alt="" src="./attention-cover.jpg">':'<span class="glyph">'+icon("book")+'</span>')+'<div><span class="kicker">继续阅读</span><strong>'+esc(recent.title)+'</strong><span class="meta">'+(recent.id==="attn"?"上次读到 3.2.1 · Scaled Dot-Product Attention":esc(recent.author||"上次打开的论文"))+'</span></div><span class="arrow" aria-hidden="true">→</span></button>':'';
  const tabs=p?'<div class="tabs" role="group" aria-label="项目内容">'+[["论文",p.papers.length],["讨论",p.chats.length],["笔记",p.notes.length]].map(([t,n])=>'<button class="tab '+(t===view.tab?'on':'')+'" data-do="tab:'+t+'" aria-pressed="'+(t===view.tab)+'">'+t+' <span class="count">'+n+'</span></button>').join('')+'</div>':'<div class="filters">'+icon("search")+'<input type="text" id="search" placeholder="搜索全部论文" aria-label="搜索全部论文"></div>';
  $("#page").innerHTML=heading+(p?folderPanel(p):'')+resume+tabs+'<div id="rows"></div>'+(p&&view.tab!=="笔记"?'<form class="qbox" id="ask">'+icon("sparkle")+'<input id="question" aria-label="向项目提问" placeholder="'+esc("向「"+p.name+"」的论文提问…")+'"><button class="ic" title="开始项目讨论" aria-label="开始项目讨论">'+icon("arrowUp")+'</button></form>':"");
  list();
  if(p)paintFolder(p);
}
function list(){
  const p=project(),rows=$("#rows");
  if(!rows)return;
  if(!p||view.tab==="论文"){
    const papers=(p?p.papers:Object.keys(db.papers)).map(id=>db.papers[id]).filter(q=>q&&q.title.toLowerCase().includes(search.toLowerCase()));
    rows.innerHTML=papers.map(q=>'<button class="bookrow" data-do="paper:'+esc(q.id)+'"><span class="glyph">'+icon("page")+'</span><div><strong>'+esc(q.title)+'</strong><span class="meta">'+esc([q.author,q.status].filter(Boolean).join(" · ")||"本地 PDF")+'</span></div><span class="trailing">阅读 →</span></button>').join("")||'<p class="empty">'+(search?'没有找到匹配的论文。':'这里还没有论文。点「添加论文」开始。')+'</p>';
    return;
  }
  const notes=view.tab==="笔记",items=notes?p.notes:p.chats;
  rows.innerHTML=items.map(e=>'<button class="note-row" data-do="'+(notes?'note:':'chat:')+esc(e.id)+'">'+icon(notes?"edit":"note")+'<div><strong>'+esc(e.title)+'</strong><span class="meta">'+esc(e.paper?db.papers[e.paper]?.title:p.name)+'</span></div><span class="arrow">›</span></button>').join("")||(notes?'<p class="empty">还没有项目笔记。</p>':'<p class="empty">从下方输入框开始一次项目讨论。</p>');
  if(notes)rows.insertAdjacentHTML("beforeend",'<div class="tools">'+act("write","写笔记","btn","edit")+'</div>');
}
const modal=$("#dialog");
function dialog(title,body){modal.innerHTML='<div class="modal-head"><h2>'+esc(title)+'</h2>'+iconButton("close","关闭","x")+'</div>'+body;if(!modal.open)modal.showModal();}
function source(id,symbol,title,sub){return '<button class="source" data-do="'+id+'">'+icon(symbol)+'<div><strong>'+esc(title)+'</strong><span class="src-small">'+esc(sub)+'</span></div></button>';}
function add(){
  const p=project();
  dialog(p?'添加到 '+p.name:'添加到全部论文',source("upload","upload","选择 PDF","从电脑选择一篇或多篇论文")+(p?source("pick","book","从文献库选择","引用已有论文，共用原文和阅读笔记")+source("folder","folder","关联本机文件夹","自动收录目录中的 PDF，可开启自动翻译"):""));
}
function settings(create){
  const p=create?null:project();
  dialog(create?'新建项目':'项目设置','<form id="editProject" class="form" data-create="'+create+'"><label>项目名称<input class="field" name="name" required maxlength="80" value="'+esc(p?.name||"")+'" autofocus></label><label>项目说明<textarea name="description" rows="3" placeholder="这个项目想研究什么？">'+esc(p?.description||"")+'</textarea></label>'+
    (p?act("folder","管理文件夹与自动翻译","btn","folder"):"")+'<div class="right"><button class="primary">'+(create?'创建项目':'保存')+'</button></div></form>');
}
function pick(){
  const p=project(),others=Object.values(db.papers).filter(q=>!p.papers.includes(q.id));
  dialog("从文献库选择",others.length?'<form id="pickForm">'+others.map(q=>'<label class="pick"><input type="checkbox" name="id" value="'+esc(q.id)+'"><span>'+esc(q.title)+'</span></label>').join("")+'<div class="right"><button class="primary">加入当前项目</button></div></form>':'<p class="empty">文献库里的论文都已在此项目中。</p>');
}
function noteForm(){
 const q=view.kind==="paper"?view.id:"";
 dialog("写笔记",'<form class="form" id="noteForm" data-paper="'+esc(q)+'"><label>标题<input class="field" name="title" required></label><label>笔记<textarea rows="5" name="body" required></textarea></label><div class="right"><button class="primary">保存到项目</button></div></form>');
}
function renderEntry(){
 const p=project(),chat=view.kind==="chat",entry=(chat?p.chats:p.notes).find(e=>e.id===view.id);
 if(!entry)return go(p.id,chat?"讨论":"笔记");
 const linked=entry.paper&&db.papers[entry.paper];
 $("#page").innerHTML='<article class="reader">'+act("back","返回"+p.name,"ghost","back")+'<h1>'+esc(entry.title)+'</h1><p class="meta">'+esc(chat?'项目讨论 · '+p.name:'项目笔记 · '+p.name)+'</p><p class="reply">'+esc(chat?(entry.answer||'问题已保存到这个项目。此设计预览未连接问答模型。'):entry.text)+'</p>'+(linked?'<div class="excerpt"><span class="meta">'+(chat?'讨论来源':'关联论文')+'</span><br>'+act("paper:"+linked.id,linked.title,"ghost","page")+'</div>':'')+'</article>';
}
async function renderPaper(){
 const q=db.papers[view.id],p=project(),sample=examples[q.id];
 $("#page").innerHTML='<article class="reader">'+act("back",p?'返回 '+p.name:'返回全部论文',"ghost","back")+'<h1>'+esc(q.title)+'</h1><p class="meta">'+esc([q.author,q.status].filter(Boolean).join(" · ")||"本地 PDF")+'</p><div id="body"></div>'+(p?'<div class="tools">'+act("write","写项目笔记","btn","edit")+act("paperChat","围绕这篇讨论","btn","note")+'</div>':'')+'</article>';
 if(q.serverId){
   const reader="/read/"+encodeURIComponent(q.serverId);
   $("#body").innerHTML='<p>'+esc(q.status||"已入库")+'</p><a class="primary" target="_blank" rel="noopener" href="'+reader+'">打开 EasyRead 阅读器 ↗</a>';
   return;
 }
 if(sample){
   $("#body").innerHTML='<h2>'+esc(sample.section)+'</h2><span class="meta">示例阅读摘记</span><p>'+esc(sample.body)+'</p>'+(sample.prompt?'<p>'+esc(sample.prompt)+'</p>':'')+'<a href="'+sample.url+'" target="_blank" rel="noopener">打开论文原文 ↗</a>';return;
 }

}
function question(text,paper=null){
 const p=project();if(!p||!text.trim())return;
 const e={id:uid(),title:text.trim(),paper};p.chats.unshift(e);stash();go(p.id,"讨论","chat",e.id);
}
async function action(raw){
 const cut=raw.indexOf(":"),type=cut<0?raw:raw.slice(0,cut),id=cut<0?"":raw.slice(cut+1),p=project();
 if(type==="menu"){document.body.classList.add("nav-open");$("#scrim").hidden=false;$("#side").inert=false;}
 else if(type==="close"){modal.close();}
 else if(type==="project")go(id);
 else if(type==="library")go(null);
 else if(type==="back")go(view.project,view.kind==="chat"?"讨论":view.kind==="note"?"笔记":"论文");
 else if(type==="tab")go(view.project,id);
 else if(type==="new"||type==="settings")settings(type==="new");
 else if(type==="add")add();
 else if(type==="pick")pick();
 else if(type==="upload")selectPDFs();
 else if(type==="folder")folderDialog(p);
 else if(type==="chooseFolder")await chooseFolder();
 else if(type==="disconnect")await disconnectFolder(p);
 else if(type==="paper"){if(p){p.recent=id;stash();}go(view.project,"论文","paper",id);}
 else if(type==="chat"||type==="note")go(view.project,type==="chat"?"讨论":"笔记",type,id);
 else if(type==="write")noteForm();
 else if(type==="paperChat")dialog("围绕这篇论文讨论",'<form class="form" id="paperAsk"><label>问题<textarea name="question" required rows="3" autofocus></textarea></label><div class="right"><button class="primary">保存问题</button></div></form>');
}
document.addEventListener("click",event=>{
 const el=event.target.closest("[data-do]");if(el){event.preventDefault();action(el.dataset.do).catch(error=>info(error.message||"操作未完成"));}
});
document.addEventListener("input",e=>{if(e.target.id==="search"){search=e.target.value;list();}});
document.addEventListener("submit",e=>{
 e.preventDefault();const f=e.target,fd=new FormData(f),p=project();
 if(f.getAttribute("id")==="ask")return question($("#question").value);
 if(f.getAttribute("id")==="paperAsk"){const val=fd.get("question").trim();if(!val)return;modal.close();return question(val,view.id);}
 if(f.getAttribute("id")==="editProject"){
   const name=fd.get("name").trim();if(!name)return;
   const target=f.dataset.create==="true"?{id:uid(),papers:[],recent:null,chats:[],notes:[]}:p;
   target.name=name;target.description=fd.get("description").trim();
   if(f.dataset.create==="true")db.projects.push(target);
   stash();modal.close();go(target.id);
 }else if(f.getAttribute("id")==="pickForm"){
   const ids=fd.getAll("id");if(!ids.length){info("先选一篇论文");return;}
   p.papers=[...new Set([...p.papers,...ids])];stash();modal.close();go(p.id);info("已加入 "+p.name);
 }else if(f.getAttribute("id")==="noteForm"){
   const title=fd.get("title").trim(),text=fd.get("body").trim();if(!title||!text)return;
   const note={id:uid(),title,text,paper:f.dataset.paper||null};
   p.notes.unshift(note);stash();modal.close();go(p.id,"笔记","note",note.id);
 }
});
$("#scrim").onclick=closeNav;
document.addEventListener("keydown",e=>{if(e.key==="Escape")closeNav();});


