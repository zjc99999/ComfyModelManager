/* ComfyModelManager frontend */
const $ = id => document.getElementById(id);
let currentPlan = null;
let currentKeep = null;
let planMode = 'manual';
let activeJob = null;
let jobTimer = null;

function toast(msg, err=false){
  const t = $('toast');
  t.textContent = msg;
  t.className = 'toast show' + (err ? ' err' : '');
  setTimeout(()=>t.className='toast', 2600);
}

async function api(path, body){
  const opt = body !== undefined ? {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
  } : {};
  const r = await fetch(path, opt);
  const d = await r.json();
  if(!r.ok || d.error) throw new Error(d.error || ('HTTP '+r.status));
  return d;
}

// ---------- tabs ----------
function prefill(){
  const set=(id,v)=>{ if(v && !$(id).value) $(id).value=v; };
  set('scan-root','D:\\Ai\\ComfyUI_windows_portable');
  set('plan-src','D:\\Ai\\ComfyUI_windows_portable\\ComfyUI\\models');
  set('plan-repo','E:\\AIStore\\ComfyModels');
  set('plan-old','E:\\AIStore\\ComfyUI_windows_portable\\ComfyUI\\models');
  set('cfg-root','E:\\AIStore\\ComfyUI_windows_portable');
  set('cfg-repo','E:\\AIStore\\ComfyModels');
  set('verify-src','D:\\Ai\\ComfyUI_windows_portable\\ComfyUI\\models');
  set('verify-repo','E:\\AIStore\\ComfyModels');
  set('hc-src','D:\\Ai\\ComfyUI_windows_portable\\ComfyUI\\models');
  set('hc-repo','E:\\AIStore\\ComfyModels');
  set('snap-root','D:\\Ai\\ComfyUI_windows_portable');
  set('wf-root','D:\\Ai\\ComfyUI_windows_portable');
}

$('tabs').addEventListener('click', e=>{
  const b = e.target.closest('.tab');
  if(!b) return;
  document.querySelectorAll('.tab').forEach(x=>x.classList.remove('active'));
  document.querySelectorAll('.panel').forEach(x=>x.classList.remove('active'));
  b.classList.add('active');
  $('panel-'+b.dataset.tab).classList.add('active');
  if(b.dataset.tab==='rollback') loadRollbackInfo();
  if(b.dataset.tab==='scan') loadQuickPaths();
  if(b.dataset.tab==='hotcold'){ if($('hc-repo').value&&$('hc-dir').value) loadHotFiles(); loadHotList(); }
  if(b.dataset.tab==='snapshot') loadSnapshots();
});

// ---------- config / quick paths ----------
async function loadQuickPaths(){
  try{
    const c = await api('/api/config');
    const roots = c.config?.scanRoots || ['D:\\Ai\\ComfyUI_windows_portable','E:\\AIStore\\ComfyUI_windows_portable'];
    const box = $('quick-paths');
    box.innerHTML = '';
    roots.forEach(p=>{
      const b=document.createElement('button');
      b.textContent = p;
      b.onclick = ()=>{ $('scan-root').value = p; doScan(); };
      box.appendChild(b);
    });
  }catch(e){}
}

// ---------- ① 体检 ----------
async function doScan(){
  const root = $('scan-root').value.trim();
  if(!root) return toast('请填写 ComfyUI 根目录', true);
  try{
    toast('扫描中…');
    const d = await api('/api/scan', {root});
    renderScan(d.install);
    toast('扫描完成');
  }catch(e){ toast(e.message, true); }
}

function fmtGB(g){ return g>=1 ? g.toFixed(1)+' GB' : (g*1024).toFixed(0)+' MB'; }

function renderScan(i){
  if(!i.exists){ $('scan-result').innerHTML = '<div class="notice warn">目录不存在：'+esc(i.root)+'</div>'; return; }
  let h = '<div class="stat-grid">';
  h += stat('安装目录', esc(i.root));
  h += stat('模型目录', i.models_exists?'存在':'缺失');
  h += stat('自定义节点', i.custom_nodes+' 个');
  h += stat('占用进程', i.processes.length+' 个', i.processes.length>0?'warn':'');
  h += '</div>';
  // disks
  h += '<div class="card"><h3>磁盘</h3><table><tr><th>盘符</th><th>卷标</th><th>类型</th><th>总容量</th><th>可用</th></tr>';
  i.disks.forEach(d=>{
    const badge = d.type==='SSD'?'<span class="badge ssd">SSD</span>':d.type==='HDD'?'<span class="badge hdd">HDD</span>':'<span class="badge">'+d.type+'</span>';
    h += `<tr><td>${d.device}</td><td>${esc(d.label||'-')}</td><td>${badge}</td><td class="num">${d.size_gb} GB</td><td class="num">${d.free_gb} GB</td></tr>`;
  });
  h += '</table></div>';
  // yaml + junctions
  h += '<div class="card"><h3>配置状态</h3>';
  h += `<p>extra_model_paths.yaml：${i.yaml.exists?'<span class="badge ok">已配置</span>':'<span class="badge">未配置</span>'}</p>`;
  h += `<p>已存在联接：${i.junctions.length} 个${i.junctions.length?'（'+i.junctions.map(x=>esc(x.name)).join(', ')+'）':''}</p>`;
  h += `<p>监听端口：${Object.keys(i.ports).length?Object.keys(i.ports).join(', '):'无 ComfyUI 端口在监听'}</p>`;
  h += '</div>';
  // dirs
  h += '<div class="card"><h3>模型目录（按大小）</h3><table><tr><th>目录</th><th>大小</th><th>文件数</th><th>状态</th></tr>';
  i.model_dirs.forEach(d=>{
    const st = d.is_junction ? '<span class="badge ok">联接→'+esc(d.target||'?')+'</span>' : (d.size_gb>0.1?'<span class="badge warn">本地实体</span>':'<span class="badge">空</span>');
    h += `<tr><td>${esc(d.name)}</td><td class="num">${fmtGB(d.size_gb)}</td><td class="num">${d.files}</td><td>${st}</td></tr>`;
  });
  h += '</table></div>';
  $('scan-result').innerHTML = h;
  // autofill plan fields
  $('plan-src').value = i.models_path;
  if(i.disks.length){
    const target = i.disks.filter(d=>d.device!==i.models_path.substring(0,2))[0] || i.disks[0];
    if(target && !$('plan-repo').value) $('plan-repo').value = target.device+'\\AIStore\\ComfyModels';
  }
}

function stat(k,v,cls=''){ return `<div class="stat"><div class="k">${k}</div><div class="v ${cls}">${v}</div></div>`; }
function esc(s){ return String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }

// ---------- ② 规划（双模式） ----------
function setPlanMode(mode){
  planMode=mode;
  $('mode-manual').classList.toggle('active',mode==='manual');
  $('mode-workflow').classList.toggle('active',mode==='workflow');
  $('plan-manual').style.display=mode==='manual'?'block':'none';
  $('plan-workflow').style.display=mode==='workflow'?'block':'none';
  $('plan-result').innerHTML='';
}

async function loadWorkflows(){
  const root=$('wf-root').value.trim()||$('scan-root').value.trim();
  if(!root) return toast('请填 ComfyUI 根目录',true);
  try{
    toast('扫描工作流…');
    const d=await api('/api/workflows?root='+encodeURIComponent(root));
    const box=$('wf-list'); box.innerHTML='';
    window._wfData=d.result;
    const groups=d.result.groups||{};
    ['use','01','api','all','root'].forEach(g=>{
      if(!groups[g]) return;
      const h=document.createElement('div'); h.className='wf-group';
      h.textContent=g==='use'?'use · 常用（默认勾选）':g;
      box.appendChild(h);
      groups[g].forEach(w=>{
        const row=document.createElement('div'); row.className='d';
        const checked=g==='use'?'checked':'';
        row.innerHTML=`<input type="checkbox" value="${esc(w.path)}" ${checked}>
          <span class="nm">${esc(w.name)}</span><span class="sz">${w.size_kb} KB</span>`;
        box.appendChild(row);
      });
    });
    toast(`找到 ${d.result.count} 个工作流`);
  }catch(e){ toast(e.message,true); }
}

async function doWorkflowPlan(){
  const src=$('plan-src').value.trim(),repo=$('plan-repo').value.trim();
  const root=$('wf-root').value.trim()||$('scan-root').value.trim();
  if(!src||!repo||!root) return toast('请填源目录、仓库、ComfyUI 根目录',true);
  const wfs=[...document.querySelectorAll('#wf-list input:checked')].map(x=>x.value);
  if(!wfs.length) return toast('请至少勾选一个工作流',true);
  // candidate dirs from the source
  let dirs=[];
  try{ const sd=await api('/api/scan-path',{path:src}); dirs=(sd.scan.dirs||[]).filter(x=>x.size_gb>0.01).map(x=>x.name); }
  catch(e){ return toast(e.message,true); }
  try{
    toast('解析依赖…');
    const d=await api('/api/workflow/keep',{root,src,repo,workflows:wfs,dirs});
    currentKeep=d.keep; currentPlan=d.plan; currentPlan._keepMode=true;
    renderKeepPlan(d.keep,d.plan);
    $('btn-migrate').disabled=false;
    $('execute-summary').innerHTML=`工作流保留方案：<b>${d.keep.keep_files.length}</b> 个模型保留在 SSD（${d.keep.keep_total_gb} GB），迁移 <b>${d.plan.total_migrate_gb} GB</b>。`;
  }catch(e){ toast(e.message,true); }
}

function renderKeepPlan(keep,plan){
  let h='<div class="stat-grid">';
  h+=stat('保留 SSD',plan.total_keep_gb+' GB');
  h+=stat('迁移到仓库',plan.total_migrate_gb+' GB');
  h+=stat('目标可用',plan.free_gb+' GB');
  h+=stat('空间校验',plan.enough?'<span class="badge ok">充足</span>':'<span class="badge warn">不足</span>');
  h+='</div>';
  h+='<h3>各目录处理</h3><table><tr><th>目录</th><th>总大小</th><th>保留 SSD</th><th>迁移</th><th>方式</th></tr>';
  plan.rows.forEach(r=>{
    const mode=r.mode==='whole_keep'?'<span class="badge ok">整目录保留</span>':r.mode==='partial'?`<span class="badge">保留 ${r.keep_files} 个</span>`:'<span class="badge">全部迁移</span>';
    h+=`<tr><td>${esc(r.dir)}</td><td class="num">${r.size_gb}GB</td><td class="num">${r.keep_gb}GB</td><td class="num">${r.migrate_gb}GB</td><td>${mode}</td></tr>`;
  });
  h+='</table>';
  if(keep.missing.length) h+='<div class="notice warn">工作流引用但磁盘上未找到的模型（'+keep.missing.length+' 个，不影响迁移）：<br>'+keep.missing.slice(0,8).map(m=>esc(m.workflow)+' → '+esc(m.file)).join('<br>')+'</div>';
  if(plan.warnings.length) h+='<div class="notice warn">'+plan.warnings.map(esc).join('<br>')+'</div>';
  h+='<h3>处理概要</h3><pre>'+esc(plan.cmd_preview)+'</pre>';
  $('plan-result').innerHTML=h;
}

async function loadPlanDirs(){
  const src = $('plan-src').value.trim();
  if(!src) return toast('请填源 models 目录', true);
  try{
    const d = await api('/api/scan-path', {path:src});
    const box = $('plan-dirlist');
    box.innerHTML='';
    (d.scan.dirs||[]).filter(x=>x.size_gb>0.01).forEach(x=>{
      const row=document.createElement('div');
      row.className='d';
      row.innerHTML=`<input type="checkbox" value="${esc(x.name)}" ${x.is_junction?'disabled':''}>
        <span class="nm">${esc(x.name)}</span>
        <span class="bar-wrap"><i style="width:${Math.min(100,x.size_gb/80*100)}%"></i></span>
        <span class="sz">${fmtGB(x.size_gb)}</span>
        <span class="badge">${x.is_junction?'联接':'实体'}</span>`;
      box.appendChild(row);
    });
    if(!box.children.length) box.innerHTML='<div class="notice">没有可迁移的非空目录</div>';
    toast('目录已读取');
  }catch(e){ toast(e.message,true); }
}

async function doPlan(){
  const src=$('plan-src').value.trim(), repo=$('plan-repo').value.trim();
  const dirs=[...document.querySelectorAll('#plan-dirlist input:checked')].map(x=>x.value);
  if(!src||!repo||!dirs.length) return toast('请填好路径并至少勾选一个目录',true);
  try{
    const d=await api('/api/plan',{src,repo,dirs,strategy:'all'});
    currentPlan=d.plan;
    renderPlan(d.plan);
    $('btn-migrate').disabled=false;
    $('execute-summary').innerHTML = `已生成方案：<b>${dirs.length}</b> 个目录，共 <b>${d.plan.total_gb} GB</b> → <b>${esc(repo)}</b>`;
  }catch(e){ toast(e.message,true); }
}

function renderPlan(p){
  let h='<div class="stat-grid">';
  h+=stat('选中目录',p.selected.length+' 个');
  h+=stat('迁移体积',p.total_gb+' GB');
  h+=stat('目标可用',p.free_gb+' GB');
  h+=stat('空间校验',p.enough?'<span class="badge ok">充足</span>':'<span class="badge warn">不足</span>');
  h+='</div>';
  if(p.warnings.length) h+='<div class="notice warn">'+p.warnings.map(esc).join('<br>')+'</div>';
  if(p.conflicts.length) h+='<div class="notice warn">目标已有同名目录：'+p.conflicts.map(esc).join(', ')+'</div>';
  h+='<h3>命令预览</h3><pre>'+esc(p.cmd_preview)+'</pre>';
  $('plan-result').innerHTML=h;
}

// ---------- job polling (global floating panel) ----------
function showFloatingJob(){
  $('floating-job').classList.add('show');
  const s=$('fj-status'); s.textContent='运行中'; s.className='fj-status';
}
function hideFloatingJob(){ $('floating-job').classList.remove('show'); }

function startJob(jid){
  activeJob=jid;
  showFloatingJob();
  $('fj-log').innerHTML='';
  $('fj-bar').style.width='0%';
  $('fj-pct').textContent='准备中…';
  // keep the execute-page log in sync too (if the user is on that tab)
  $('job-area').style.display='block';
  $('job-log').innerHTML='';
  $('job-bar').style.width='0%';
  if(jobTimer) clearInterval(jobTimer);
  let last=0;
  jobTimer=setInterval(async()=>{
    try{
      const d=await api('/api/job/events?id='+jid);
      (d.events||[]).slice(last).forEach(ev=>appendEvent(ev));
      last=d.events.length;
      const st=await api('/api/job/status?id='+jid);
      if(st.job?.status==='done'){
        clearInterval(jobTimer);
        if(st.job.error){
          setJobStatus('error','失败');
          $('fj-pct').textContent='失败: '+st.job.error;
          toast('任务失败: '+st.job.error,true);
        } else {
          $('fj-bar').style.width='100%'; $('job-bar').style.width='100%';
          setJobStatus('done','已完成');
          $('fj-pct').textContent='✓ 完成';
          toast('任务完成');
          setTimeout(hideFloatingJob, 6000);
        }
      }
      if(st.job?.status==='error'){
        clearInterval(jobTimer); setJobStatus('error','失败'); toast('任务失败',true);
        setTimeout(hideFloatingJob, 8000);
      }
      if(d.done && !st.job) clearInterval(jobTimer);
    }catch(e){}
  },700);
}
function setJobStatus(cls,text){
  const s=$('fj-status'); s.textContent=text; s.className='fj-status'+(cls?' '+cls:'');
}
function appendEvent(ev){
  const d=ev.data||{};
  let msg='';
  if(ev.kind==='progress'){
    if(d.stage==='move') msg=`[${d.index}/${d.total}] 迁移 ${d.dir}`;
    else if(d.stage==='file'){
      msg=`  · [${d.index}/${d.total_files}] ${d.file} ${d.size||''}`;
      if(d.total_files){
        const pct=Math.round(d.index/d.total_files*100);
        $('fj-bar').style.width=pct+'%'; $('job-bar').style.width=pct+'%';
        $('fj-pct').textContent=`${d.dir}: ${d.index}/${d.total_files} 个文件 (${pct}%)`;
      }
    }
    else if(d.stage==='moved'){ msg=`✓ 完成 ${d.dir}`; }
    else if(d.stage==='merge') msg=`并入已有模型 ${d.dir}`;
    else if(d.stage==='skipmerge') msg=`跳过并入（源与目标相同，直接迁移）`;
    else if(d.stage==='unlink') msg=`移除联接 ${d.dir}: ${d.msg}`;
    else if(d.stage==='skip') msg=`跳过 ${d.dir}`;
    else if(d.stage==='hotcopy') msg=`回热复制 ${d.dir}`;
    else if(d.stage==='rollback') msg=`回滚 ${d.dir}`;
    else if(d.stage==='cold') msg=`撤销回热 ${d.file||d.dir}`;
    else if(d.stage==='keep') msg=`[${d.index}/${d.total}] 保留 ${d.dir} 的 ${d.kept} 个模型在 SSD`;
    else if(d.stage==='skipkeep') msg=`⊘ ${d.dir} 整目录保留在 SSD`;
    else if(d.stage==='done') msg='✓ 迁移收尾完成';
    else msg=JSON.stringify(d);
  } else if(ev.kind==='done') msg='✓ 全部完成';
  else if(ev.kind==='error') msg='✗ 错误: '+d.message;
  else msg=ev.kind+' '+JSON.stringify(d);
  const div=document.createElement('div');
  div.textContent=msg;
  if(ev.kind==='error')div.className='e';
  if(ev.kind==='done')div.className='d';
  $('fj-log').appendChild(div);
  $('job-log').appendChild(div.cloneNode(true));
  $('fj-log').scrollTop=$('fj-log').scrollHeight;
  $('job-log').scrollTop=$('job-log').scrollHeight;
  if(d.stage==='moved'&&d.total){
    const pct=Math.round(d.done/d.total*100);
    $('fj-bar').style.width=pct+'%'; $('job-bar').style.width=pct+'%';
  }
}

// ---------- ③ 执行 ----------
async function doMigrate(){
  if(!currentPlan) return toast('请先生成方案',true);
  if(currentPlan._keepMode){
    const keepN=currentKeep?currentKeep.keep_files.length:0;
    if(!confirm(`确认按工作流保留方案迁移？\n\n保留 ${keepN} 个模型在 SSD，迁移 ${currentPlan.total_migrate_gb} GB 到仓库。\n请确保 ComfyUI 未运行。`)) return;
    if(!confirm('再次确认：真的开始迁移吗？')) return;
    try{
      const d=await api('/api/migrate-keep',{
        src:currentPlan.src_models||$('plan-src').value.trim(),
        repo:currentPlan.repo||$('plan-repo').value.trim(),
        keep_files:currentKeep.keep_files,
        keep_dirs:currentKeep.keep_dirs
      });
      startJob(d.job);
    }catch(e){ toast(e.message,true); }
    return;
  }
  if(!confirm(`确认迁移 ${currentPlan.selected.length} 个目录（${currentPlan.total_gb} GB）？\n\n将移动文件并在原路径建立目录联接。此操作耗时较长，请确保 ComfyUI 未运行。`)) return;
  if(!confirm('再次确认：真的开始迁移吗？此操作会移动模型文件。')) return;
  try{
    const d=await api('/api/migrate',{
      src:currentPlan.src_models, repo:currentPlan.repo,
      dirs:currentPlan.selected.map(x=>x.name),
      merge:$('plan-merge').checked, e_old:$('plan-old').value.trim()||null
    });
    startJob(d.job);
  }catch(e){ toast(e.message,true); }
}

// ---------- ④ 配置 ----------
async function doConfigure(){
  const root=$('cfg-root').value.trim(), repo=$('cfg-repo').value.trim();
  if(!root||!repo) return toast('请填根目录与仓库',true);
  if(!confirm('确认生成配置？将写入 extra_model_paths.yaml 并建立自定义目录联接。')) return;
  try{
    toast('生成中…');
    const d=await api('/api/configure',{root,repo,e_models:$('cfg-models').value.trim()||null,port:+$('cfg-port').value||8189});
    let h='<div class="notice ok">配置已生成</div>';
    h+='<p>yaml：'+esc(d.yaml)+'</p>';
    h+='<p>备份：'+(d.backup?esc(d.backup):'（原文件不存在）')+'</p>';
    h+='<p>已建联接：'+(d.junctions.length?d.junctions.map(esc).join(', '):'无')+'</p>';
    h+='<p>启动脚本：'+esc(d.bat)+'</p>';
    $('cfg-result').innerHTML=h;
    toast('配置完成');
  }catch(e){ toast(e.message,true); }
}

// ---------- ⑤ 验证 ----------
async function doVerify(){
  const src=$('verify-src').value.trim(), repo=$('verify-repo').value.trim();
  if(!src||!repo) return toast('请填源目录与仓库',true);
  try{
    const d=await api('/api/verify',{src,repo,e_models:$('verify-e').value.trim()||null});
    const r=d.result;
    let h='<div class="stat-grid">';
    h+=stat('验证结果',r.ok?'<span class="badge ok">通过</span>':'<span class="badge warn">有问题</span>');
    h+=stat('源盘可用',(r.src_free_gb??'-')+' GB');
    h+=stat('仓库体积',r.repo_size_gb+' GB');
    h+='</div>';
    if(r.issues.length){ h+='<div class="notice warn"><b>发现问题：</b><br>'+r.issues.map(esc).join('<br>')+'</div>'; }
    else h+='<div class="notice ok">所有链接与目录检查通过。</div>';
    $('verify-result').innerHTML=h;
  }catch(e){ toast(e.message,true); }
}

// ---------- ⑥ 回滚 ----------
async function loadRollbackInfo(){
  try{
    const d=await api('/api/manifest');
    const m=d.manifest||{};
    const n=(m.migrations||[]).length;
    const snaps=(m.snapshots||[]).length;
    $('rollback-info').innerHTML=`可回滚迁移记录：<b>${n}</b> 条；节点快照：<b>${snaps}</b> 个。`+(n?'<br>最近一次：'+esc((m.migrations[n-1].time||'')+' '+(m.migrations[n-1].dirs||[]).join(', ')):'');
  }catch(e){ $('rollback-info').textContent=e.message; }
}
async function doRollback(){
  if(!confirm('确认回滚最近一次迁移？将把模型搬回原盘并删除链接。')) return;
  if(!confirm('再次确认：真的回滚吗？')) return;
  try{
    const d=await api('/api/rollback',{});
    startJob(d.job);
  }catch(e){ toast(e.message,true); }
}

// ---------- ⑦ 热冷调优 ----------
async function loadHotFiles(){
  const repo=$('hc-repo').value.trim(), dir=$('hc-dir').value.trim();
  const box=$('hc-files');
  if(!repo||!dir){ box.innerHTML=''; return; }
  try{
    const fl=await api('/api/list-files',{path:repo+'\\'+dir});
    box.innerHTML='';
    (fl.files||[]).forEach(f=>{
      const row=document.createElement('div');
      row.className='d';
      row.innerHTML=`<span class="nm">${esc(f.name)}</span><span class="sz">${fmtGB(f.size_gb)}</span>`;
      row.onclick=()=>{ $('hc-file').value=f.name; };
      box.appendChild(row);
    });
    if(!box.children.length) box.innerHTML='<div class="notice">目录不存在或无文件（确认目录名正确）</div>';
  }catch(e){ box.innerHTML='<div class="notice">'+esc(e.message)+'</div>'; }
}
async function doHotcold(){
  const src=$('hc-src').value.trim(),repo=$('hc-repo').value.trim(),dir=$('hc-dir').value.trim(),file=$('hc-file').value.trim();
  if(!src||!repo||!dir||!file) return toast('请填全四项',true);
  if(!confirm(`确认把 ${file} 回热到本地 SSD？\n标准目录只复制这一个文件，并自动给 D 端配 yaml；其余模型仍从 E 盘可见。`)) return;
  if(!confirm('再次确认：真的开始回热吗？')) return;
  try{
    const d=await api('/api/hotcold',{src,repo,dir,file});
    startJob(d.job);
    setTimeout(loadHotList,1500);
  }catch(e){ toast(e.message,true); }
}
async function loadHotList(){
  try{
    const d=await api('/api/hot/list');
    const box=$('hot-list');
    box.innerHTML='';
    if(!d.entries.length){ box.innerHTML='<div class="notice">暂无回热记录</div>'; return; }
    d.entries.forEach((e,i)=>{
      const div=document.createElement('div');
      div.className='snap-item';
      div.innerHTML=`<b>${esc(e.dir)}</b> → ${esc(e.file)}<br><span class="badge">${e.mode==='single'?'单文件':'整目录'}</span> ${esc(e.time||'')}`;
      const b=document.createElement('button'); b.className='btn small'; b.textContent='撤销回热';
      b.onclick=()=>doCold(e.dir,e.file);
      div.appendChild(b);
      box.appendChild(div);
    });
  }catch(e){ toast(e.message,true); }
}
async function doCold(dir,file){
  if(!confirm(`确认撤销回热 ${file}？将删除本地副本并还原配置。`)) return;
  if(!confirm('再次确认：真的撤销吗？')) return;
  try{
    const d=await api('/api/cold',{src:$('hc-src').value.trim(),dir,file});
    startJob(d.job);
    setTimeout(loadHotList,1500);
  }catch(e){ toast(e.message,true); }
}

// ---------- ⑧ 节点快照 ----------
async function loadSnapshots(){
  try{
    const d=await api('/api/snapshots');
    const box=$('snap-list');
    window._snapCache=d.snapshots;
    box.innerHTML='';
    if(!d.snapshots.length){ box.innerHTML='<div class="notice">暂无快照。用上方「导出当前节点」保存一份。</div>'; return; }
    d.snapshots.forEach((s,i)=>{
      const div=document.createElement('div');
      div.className='snap-item';
      const gitCount=(s.nodes||[]).filter(n=>n.git).length;
      div.innerHTML=`<b>快照 ${i+1} · ${esc(s.time)}</b><br>${(s.nodes||[]).length} 个节点（${gitCount} 个 git）<br>${esc(s.root||'')}`;
      const bar=document.createElement('div');
      bar.style.marginTop='8px';
      const b1=document.createElement('button'); b1.className='btn small'; b1.textContent='恢复';
      b1.onclick=()=>restoreSnap(i);
      const b2=document.createElement('button'); b2.className='btn small'; b2.textContent='查看清单';
      b2.onclick=()=>viewSnap(i);
      bar.appendChild(b1); bar.appendChild(document.createTextNode(' ')); bar.appendChild(b2);
      div.appendChild(bar);
      box.appendChild(div);
    });
  }catch(e){ toast(e.message,true); }
}
async function exportSnap(){
  const root=$('snap-root').value.trim()||$('scan-root').value.trim();
  if(!root) return toast('请填 ComfyUI 根目录',true);
  if(!confirm('确认导出当前节点清单？（扫描 '+root+' 的 custom_nodes）')) return;
  try{ const d=await api('/api/snapshot/export',{root}); toast('已导出 '+d.snapshot.count+' 个节点'); loadSnapshots(); }
  catch(e){ toast(e.message,true); }
}
function viewSnap(i){
  const all=window._snapCache||[];
  const s=all[i];
  if(!s) return toast('快照数据未加载，请重新打开该标签页',true);
  alert((s.nodes||[]).map(n=>`${n.name}${n.git?'  ->  '+n.git:''}`).join('\n')||'（无节点）');
}
async function restoreSnap(i){
  if(!confirm('确认恢复该快照？（对已有 git 节点执行 git pull，缺失节点会在报告中列出）')) return;
  if(!confirm('再次确认：真的恢复吗？')) return;
  try{ const d=await api('/api/snapshot/restore',{index:i}); toast('恢复完成，详见报告'); alert(d.result.report.join('\n')); }
  catch(e){ toast(e.message,true); }
}

// init
prefill();
loadQuickPaths();
