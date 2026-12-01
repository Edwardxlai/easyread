"use strict";
// The local EasyRead service owns the watch and translation jobs, including when this tab is closed.
let sources = [], token = "", engine = "", serial = 0, online = false;
const writing = new Map();
const sourceFor = id => sources.find(s => s.workspace === id);
function folderPanel(p) {
  return '<section class="source-panel" aria-label="项目文件夹"><div class="source-main">'+icon("folder")+
    '<div class="source-name"><b>项目文件夹</b><small id="folderPath"></small></div>'+
    '<button class="btn" id="folderManage" data-do="folder">关联文件夹</button></div>'+
    '<div class="source-translation"><label class="auto-label"><input type="checkbox" role="switch" id="autoFolder" aria-label="新 PDF 自动翻译"><span>新 PDF 自动翻译</span></label>'+
    '<small id="folderStatus" role="status"></small></div></section>';
}
function paintFolder(p) {
  const manage=$("#folderManage"),toggle=$("#autoFolder");
  if(!manage||!toggle)return;
  const source=sourceFor(p.id),busy=writing.has(p.id),path=$("#folderPath"),status=$("#folderStatus");
  path.textContent=source?.path || (online?"尚未关联":"正在连接测试库…");
  path.title=source?.path||"";
  manage.textContent=source?"管理文件夹":"关联文件夹";manage.disabled=busy||!online;
  toggle.checked=busy?writing.get(p.id):!!source?.auto_translate;toggle.disabled=busy||!online;
  if(!online)status.textContent="等待本地服务";
  else if(source?.scan?.state==="error")status.textContent=source.scan.message;
  else if(source?.scan?.state==="scanning")status.textContent="正在扫描目录…";
  else if(!source)status.textContent="关联后可自动收录目录里的 PDF";
  else status.textContent=source.auto_translate?"仅翻译开启后新增的 PDF":"仅收录 PDF";
}
function jobStatus(q) {
  const j=q.job||{};
  if(j.state==="error"||j.state==="partial")return j.error||j.message||"任务未完成";
  if(j.state==="confirm")return "等待确认翻译页数";
  if(j.state==="queued")return j.type==="translate"?"等待翻译":"等待准备原页";
  if(j.state==="running")return j.message||(j.type==="translate"?"正在翻译":"正在准备原页");
  if(q.pages&&q.done_pages-q.en_pages>=q.pages)return "已翻译";
  if(q.done_pages>q.en_pages)return "已译 "+(q.done_pages-q.en_pages)+" / "+q.pages+" 页";
  return "已收录";
}
function paperKey(id){return id==="bdfaa68d8984"?"attn":"paper-"+id;}
function redraw(){
  const active=document.activeElement,keep=active?.id==="question"||active?.id==="search";
  const text=keep?active.value:"",pos=keep?active.selectionStart:null;
  render();
  const next=keep&&document.getElementById(active.id);
  if(next){next.value=text;next.focus({preventScroll:true});next.setSelectionRange(pos,pos);}
}
async function refreshLibrary() {
  const seq=++serial;
  try {
    const res=await fetch("/api/library",{cache:"no-store"});
    if(!res.ok)throw Error("无法读取测试文献库");
    const d=await res.json();
    if(seq!==serial)return;
    online=true;token=d.token;engine=d.engine_label||d.engine;sources=d.projects||[];
    let changed=false;
    for(const q of d.items){
      const id=paperKey(q.id),paper={id,serverId:q.id,title:q.display_title||q.title_zh||q.title_en||q.id,author:[q.authors,q.year].filter(Boolean).join(" · "),status:jobStatus(q)};
      if(JSON.stringify(db.papers[id])!==JSON.stringify(paper)){db.papers[id]=paper;changed=true;}
    }
    for(const p of db.projects){
      for(const id of sourceFor(p.id)?.papers||[]){
        const key=paperKey(id);if(db.papers[key]&&!p.papers.includes(key)){p.papers.push(key);changed=true;}
      }
    }
    if(changed){stash();redraw();}else if(project())paintFolder(project());
  }catch(err){if(seq===serial){online=false;if(project())paintFolder(project());}throw err;}
}
async function post(path,body,raw=false){
  if(!token)await refreshLibrary();
  const headers={"X-Token":token};if(!raw)headers["Content-Type"]="application/json";
  const response=await fetch(path,{method:"POST",headers,body:raw?body:JSON.stringify(body)});
  const d=await response.json();if(!response.ok)throw Error(d.error||"保存失败");return d;
}
function folderDialog(p,turnOn=false){
  const s=sourceFor(p.id);
  dialog("项目文件夹",'<form id="folderForm" class="form" data-owner="'+esc(p.id)+'"><label>本机文件夹<div class="path-edit"><input class="field" id="sourcePath" aria-label="本机文件夹路径" required placeholder="选择目录，或粘贴完整路径" value="'+esc(s?.path||"")+'"><button type="button" class="btn" data-do="chooseFolder">浏览…</button></div></label>'+
    '<label class="auto-label"><input type="checkbox" role="switch" id="sourceTranslate"'+(s?.auto_translate||turnOn?" checked":"")+'>新 PDF 自动翻译</label>'+
    '<small>已有 PDF 只收录。开启后放入目录及子目录的新 PDF 会使用测试库的翻译模型'+(engine?'（'+esc(engine)+'）':'')+'。</small>'+
    '<p class="form-error" role="alert" hidden></p><div class="right">'+(s?'<button type="button" class="ghost" data-do="disconnect">解除关联</button>':'')+'<button class="primary" type="submit">保存</button></div></form>');
}
async function chooseFolder(){
  const input=$("#sourcePath"),res=await post("/api/library/pick-folder",{title:"选择项目文件夹"});
  if(!input.isConnected)return;
  if(res.path)input.value=res.path;else if(!res.supported){input.focus();info("可直接粘贴文件夹的完整路径");}
}
async function saveFolder(p,path,enabled,auto){
  if(writing.has(p.id))return;
  writing.set(p.id,enabled&&auto);paintFolder(p);
  try{
    await post("/api/library/project-folder",{workspace:p.id,path,enabled,auto_translate:auto});
    await refreshLibrary();
    if(modal.open&&$("#folderForm")?.dataset.owner===p.id)modal.close();
    info(enabled?(auto?"已关联，新 PDF 将自动翻译":"已关联，仅收录 PDF"):"已解除关联，论文保留在项目中");
  }finally{writing.delete(p.id);if(project()?.id===p.id)paintFolder(p);}
}
async function disconnectFolder(p){const s=sourceFor(p.id);if(s)await saveFolder(p,s.path,false,false);}
document.addEventListener("change",e=>{
  if(e.target.id!=="autoFolder")return;
  const p=project(),s=sourceFor(p.id),on=e.target.checked;
  if(!s){e.target.checked=false;folderDialog(p,on);return;}
  saveFolder(p,s.path,true,on).catch(err=>info(err.message));
});
document.addEventListener("submit",e=>{
  if(e.target.id!=="folderForm")return;
  e.preventDefault();const f=e.target,p=db.projects.find(q=>q.id===f.dataset.owner),input=$("#sourcePath");
  if(!input.value.trim()){input.focus();return;}
  const save=f.querySelector('[type="submit"]');save.disabled=true;
  saveFolder(p,input.value.trim(),true,$("#sourceTranslate").checked).catch(err=>{
    const msg=f.querySelector(".form-error");msg.hidden=false;msg.textContent=err.message;
  }).finally(()=>save.disabled=false);
});
function selectPDFs(){
  const p=project(),input=document.createElement("input");input.type="file";input.accept=".pdf,application/pdf";input.multiple=true;
  input.onchange=async()=>{
    const errors=[];let count=0;
    for(const file of input.files){
      try{
        const data=await post("/api/import?translate=0&name="+encodeURIComponent(file.name),file,true);
        const id=paperKey(data.id);if(p&&!p.papers.includes(id)){p.papers.push(id);stash();}count++;
      }catch(err){errors.push(file.name+" · "+err.message);}
    }
    try{await refreshLibrary();modal.close();redraw();info(errors.length?errors.join("；"):"已添加 "+count+" 篇");}catch(err){info(err.message);}
  };input.click();
}
closeNav();render();
async function poll(){
  try{await refreshLibrary();}catch{/* The next poll reconnects to the same test library. */}
  setTimeout(poll,2500);
}
poll();

