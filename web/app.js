/* ComfyModelManager frontend */
const $ = id => document.getElementById(id);
let currentPlan = null;
let currentKeep = null;
let planMode = 'manual';
let activeJob = null;
let jobTimer = null;
let jobOnDone = null;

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
  set('st-src','D:\\Ai\\ComfyUI_windows_portable\\ComfyUI\\models');
  set('st-repo','E:\\AIStore\\ComfyModels');
  set('hc-src','D:\\Ai\\ComfyUI_windows_portable\\ComfyUI\\models');
  set('hc-repo','E:\\AIStore\\ComfyModels');
  set('snap-root','D:\\Ai\\ComfyUI_windows_portable');
  set('wf-root','D:\\Ai\\ComfyUI_windows_portable');
  loadSetup();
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
  if(b.dataset.tab==='logs') loadLogs(true);
  if(b.dataset.tab==='status') loadStatus();
  if(b.dataset.tab==='launcher'){ loadInstances(); loadProxyDefaults(); }
  if(b.dataset.tab==='setup') loadSetup();
  if(b.dataset.tab==='nodes') loadNodes();
  if(b.dataset.tab==='workflow-lib') loadWfLib();
  if(b.dataset.tab==='ssd-pool') loadSsdPool();
});

// ---------- ⓪ 初始化 ----------
async function loadSetup(){
  try{
    const d = await api('/api/setup');
    const s = d.setup || {};
    $('setup-parent').value = s.instance_parent || '';
    $('setup-clone').value = s.clone_source || '';
    $('setup-repo').value = s.shared_repo || '';
    $('setup-port-start').value = s.port_start || '';
    $('setup-port-end').value = s.port_end || '';
    $('setup-dl').value = s.download_proxy || '';
    $('setup-api').value = s.api_proxy || '';
    if($('setup-ssd-pool')) $('setup-ssd-pool').value = s.ssd_pool || '';
    if($('setup-ssd-repo')) $('setup-ssd-repo').value = s.ssd_repo || '';
    if($('setup-ssd-limit')) $('setup-ssd-limit').value = s.ssd_pool_limit_gb || 150;
    if($('setup-launch-args')) $('setup-launch-args').value = s.launch_args || '';
    $('setup-result').textContent = '已读取当前配置。';
  }catch(e){ $('setup-result').textContent = '读取失败：'+e.message; }
}

async function saveSetup(){
  const body = {
    instance_parent: $('setup-parent').value.trim(),
    clone_source: $('setup-clone').value.trim(),
    shared_repo: $('setup-repo').value.trim(),
    port_start: $('setup-port-start').value.trim(),
    port_end: $('setup-port-end').value.trim(),
    download_proxy: $('setup-dl').value.trim(),
    api_proxy: $('setup-api').value.trim(),
    ssd_pool: $('setup-ssd-pool') ? $('setup-ssd-pool').value.trim() : '',
    ssd_repo: $('setup-ssd-repo') ? $('setup-ssd-repo').value.trim() : '',
    ssd_pool_limit_gb: $('setup-ssd-limit') ? $('setup-ssd-limit').value.trim() : '',
    launch_args: $('setup-launch-args') ? $('setup-launch-args').value.trim() : '',
  };
  try{
    const d = await api('/api/setup', body);
    $('setup-result').textContent = '已保存。新实例将创建在 '+d.setup.instance_parent+'\\ComfyUI-<场景>';
    toast('初始化配置已保存');
  }catch(e){ $('setup-result').textContent = '保存失败：'+e.message; toast(e.message, true); }
}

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

function startJob(jid, onDone){
  activeJob=jid;
  jobOnDone = typeof onDone==='function' ? onDone : null;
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
          if(jobOnDone){ try{ jobOnDone(st.job); }catch(e){} jobOnDone=null; }
          setTimeout(hideFloatingJob, 6000);
        }
      }
      if(st.job?.status==='error'){
        clearInterval(jobTimer); setJobStatus('error','失败'); toast('任务失败',true);
        if(jobOnDone){ jobOnDone=null; }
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

// ---------- ⑨ 查看日志 ----------
async function loadLogJobs(){
  try{
    const d = await api('/api/jobs');
    const sel = $('log-job');
    const cur = sel.value;
    sel.innerHTML = '<option value="">全部日志（app.log）</option>';
    (d.jobs||[]).forEach(j=>{
      const opt = document.createElement('option');
      opt.value = j.id;
      const label = (j.kind||'任务')+' · '+(j.updated||'')+(j.status?' ['+j.status+']':'');
      opt.textContent = label+' — '+j.id;
      sel.appendChild(opt);
    });
    sel.value = cur || '';
    logJobsLoaded = true;
  }catch(e){ /* leave the default option */ }
}
async function loadLogs(refreshJobs){
  try{
    if(refreshJobs) await loadLogJobs();
    const job = $('log-job').value.trim();
    const q = $('log-q').value.trim();
    const tail = $('log-tail').value;
    let url = '/api/logs?tail='+encodeURIComponent(tail);
    if(job) url += '&job='+encodeURIComponent(job);
    if(q) url += '&q='+encodeURIComponent(q);
    const d = await api(url);
    const box = $('log-viewer');
    if(!d.lines.length){
      box.innerHTML = '<span class="empty">（无匹配日志行）</span>';
    } else {
      box.innerHTML = d.lines.map(ln=>{
        const div = document.createElement('span');
        div.className = 'ln';
        div.textContent = ln;
        return div.outerHTML;
      }).join('');
    }
    const scope = job ? '任务 '+esc(job) : '全部日志';
    let meta = scope+'：' + (q ? ('匹配 '+d.matched+' / '+d.total+' 行') : ('共 '+d.total+' 行'));
    if(d.truncated) meta += ' · 仅显示末尾 '+d.lines.length+' 行';
    $('log-meta').textContent = meta;
    box.scrollTop = box.scrollHeight;
  }catch(e){ toast(e.message,true); }
}

// ---------- live instance console (D1 总启动器) ----------
let instLogTimer = null;
let instLogId = null;
function stripAnsi(s){
  return String(s).replace(/\x1b\[[0-9;]*m/g,'').replace(/\x1b\][^\x07]*\x07/g,'');
}
async function openInstLog(iid){
  instLogId = iid;
  $('instlog-title').textContent = '实时日志 · '+(iid==='inst-default'?'基准实例':iid);
  $('inst-console-backdrop').style.display='flex';
  $('instlog-viewer').innerHTML='<span class="empty">连接中…</span>';
  await refreshInstLog();
  if(instLogTimer) clearInterval(instLogTimer);
  instLogTimer = setInterval(refreshInstLog, 2000);
}
function closeInstLog(){
  if(instLogTimer){ clearInterval(instLogTimer); instLogTimer=null; }
  instLogId=null;
  $('inst-console-backdrop').style.display='none';
}
async function refreshInstLog(){
  if(!instLogId) return;
  try{
    const d = await api('/api/logs?source=instance&id='+encodeURIComponent(instLogId)+'&tail=3000');
    const box=$('instlog-viewer');
    // follow tail: only auto-scroll when already near bottom
    const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
    if(!d.lines.length){ box.innerHTML='<span class="empty">（日志为空——实例刚启动或尚未输出）</span>'; return; }
    box.innerHTML=d.lines.map(ln=>{
      const div=document.createElement('span'); div.className='ln'; div.textContent=stripAnsi(ln); return div.outerHTML;
    }).join('');
    $('instlog-meta').textContent='共 '+d.total+' 行'+(d.truncated?' · 仅显示末尾 '+d.lines.length+' 行':'')+' · 每 2 秒自动刷新';
    if(nearBottom) box.scrollTop=box.scrollHeight;
  }catch(e){ $('instlog-viewer').innerHTML='<span class="empty">读取失败：'+esc(e.message)+'</span>'; }
}

// ---------- ⑩ 迁移状态 ----------
async function loadStatus(){
  const src=$('st-src').value.trim(), repo=$('st-repo').value.trim();
  if(!src||!repo) return toast('请填源 models 目录与仓库',true);
  try{
    const d=await api('/api/migration-status',{src,repo});
    const r=d.result;
    let sum='<span class="badge ok">已迁移 '+r.migrated_count+'</span> · ';
    sum+='<span class="badge warn">本地实体 '+r.local_count+'</span> · 顶层目录共 '+r.rows.length+' 个';
    if(r.last_migration && r.last_migration.time){
      sum+='<br>最近迁移：'+esc(r.last_migration.time)+'（'+(r.last_migration.dirs||[]).length+' 个目录）';
    }
    $('st-summary').innerHTML=sum;
    let h='<table><thead><tr><th>目录</th><th>状态</th><th>目标 / 位置</th><th class="num">体积 GB</th><th class="num">文件数</th></tr></thead><tbody>';
    for(const row of r.rows){
      const badge=row.migrated
        ? '<span class="badge ok">已迁移</span>'
        : '<span class="badge warn">本地实体</span>';
      const loc=esc(row.target || (row.in_repo?'(仓库有副本，但本目录为实体)':'本地'));
      h+='<tr><td><a href="javascript:;" onclick="loadStatusDetail(\''+encodeURIComponent(row.dir)+'\')">'+esc(row.dir)+'</a></td>'
        +'<td>'+badge+'</td><td>'+loc+'</td><td class="num">'+row.size_gb+'</td><td class="num">'+row.files+'</td></tr>';
    }
    h+='</tbody></table>';
    $('st-table').innerHTML=h;
    $('st-detail').innerHTML='';
  }catch(e){ toast(e.message,true); }
}

async function loadStatusDetail(dirEnc){
  const src=$('st-src').value.trim(), repo=$('st-repo').value.trim();
  const dir=decodeURIComponent(dirEnc);
  try{
    const d=await api('/api/migration-status',{src,repo,dir});
    const r=d.result;
    let h='<div class="notice ok">目录 <b>'+esc(r.dir)+'</b> · '
      +(r.junction?('已迁移 → '+esc(r.target)):'本地实体')+' · '
      +r.count+' 个文件 · 共 '+r.total_gb+' GB</div>';
    if(r.count){
      h+='<table><thead><tr><th>文件（相对路径）</th><th class="num">大小 GB</th></tr></thead><tbody>';
      const shown=r.files.slice(0,300);
      for(const f of shown) h+='<tr><td>'+esc(f.path)+'</td><td class="num">'+f.size_gb+'</td></tr>';
      h+='</tbody></table>';
      if(r.count>shown.length) h+='<div class="tip">仅显示前 '+shown.length+' 个文件，共 '+r.count+' 个。</div>';
    }else{
      h+='<div class="notice">该目录下没有文件。</div>';
    }
    $('st-detail').innerHTML=h;
    $('st-detail').scrollIntoView({behavior:'smooth',block:'nearest'});
  }catch(e){ toast(e.message,true); }
}

// ---------- ⑪ 总启动器 ----------
function proxyLine(ep){
  const dl = ep.download_proxy
    ? esc(ep.download_proxy)+' <span class="badge '+(ep.download_proxy_source==='instance'?'warn':'ok')+'">'+(ep.download_proxy_source==='instance'?'实例覆盖':'全局')+'</span>'
    : '<span class="badge warn">未设</span>';
  const api = ep.api_proxy
    ? esc(ep.api_proxy)+' <span class="badge '+(ep.api_proxy_source==='instance'?'warn':'ok')+'">'+(ep.api_proxy_source==='instance'?'实例覆盖':'全局')+'</span>'
    : '<span class="badge warn">未设</span>';
  return '<div style="font-size:12px;line-height:1.7">↓ '+dl+'<br>↗ '+api+'</div>';
}
// Promise-based confirmation modal (native confirm() is blocked in some frames).
function askConfirm(title, bodyHtml){
  return new Promise(resolve=>{
    $('confirm-title').textContent=title||'确认操作';
    $('confirm-body').innerHTML=bodyHtml||'';
    const bd=$('confirm-backdrop'), ok=$('confirm-ok'), cancel=$('confirm-cancel');
    bd.style.display='flex';
    const done=v=>{ bd.style.display='none'; ok.onclick=null; cancel.onclick=null; resolve(v); };
    ok.onclick=()=>done(true); cancel.onclick=()=>done(false);
  });
}
async function loadInstances(){
  try{
    const d = await api('/api/instances');
    const list = d.instances||[];
    const running = list.filter(x=>x.running).length;
    $('inst-summary').innerHTML = '<span class="badge ok">运行中 '+running+'</span> · 共 '+list.length+' 个实例 · 端口从 8188 起自动分配';
    // Upgrade dropdown: exclude the base/default instance itself.
    const up=$('up-instance');
    if(up){
      const cur=up.value;
      up.innerHTML=list.filter(x=>x.id!=='inst-default').map(x=>'<option value="'+esc(x.id)+'">'+esc(x.name)+' · '+esc(x.scene||'')+'</option>').join('');
      if(!up.options.length) up.innerHTML='<option value="">（尚无升级实例，请先新建）</option>';
      else if([...up.options].some(o=>o.value===cur)) up.value=cur;
    }
    if(!list.length){ $('inst-table').innerHTML='<div class="notice">还没有实例，先在下方新建一个。</div>'; return; }
    let h='<table><thead><tr><th>名称 / 场景</th><th>路径</th><th>端口</th><th>状态</th><th>代理（下载 / API）</th><th>操作</th></tr></thead><tbody>';
    for(const it of list){
      const st = it.running
        ? '<span class="badge ok">运行中 PID '+it.pid+'</span>'
        : (it.port_open ? '<span class="badge warn">端口被占</span>' : '<span class="badge">已停止</span>');
      const id = esc(it.id);
      const isBase = it.id==='inst-default';
      const label = isBase ? (it.running?'停止基准':'启动基准') : (it.running?'停止':'启动');
      const ops = it.running
        ? '<button class="btn" onclick="doStopInstance(\''+id+'\')">停止</button> '
          +'<button class="btn'+(isBase?' danger':'')+'" onclick="doStartInstance(\''+id+'\',true)">重启</button> '
          +'<button class="btn primary" onclick="openInstLog(\''+id+'\')">实时日志</button>'
        : '<button class="btn'+(isBase?' danger':' primary')+'" onclick="doStartInstance(\''+id+'\')">'+label+'</button>';
      h+='<tr><td><b>'+esc(it.name)+(isBase?' <span class="badge warn">基准目录·勿日常使用</span>':'')+'</b><br><span style="font-size:12px;color:#889">'+esc(it.scene||'')+'</span></td>'
        +'<td style="font-size:12px;word-break:break-all">'+esc(it.path)+'</td>'
        +'<td>'+it.port+'</td><td>'+st+'</td><td>'+proxyLine(it.effective_proxy||{})+'</td>'
        +'<td>'+ops+' <button class="btn" onclick="doMountRepo(\''+id+'\')">挂载仓库</button> '
        +'<button class="btn" onclick="doRemoveInstance(\''+id+'\')">移除</button></td></tr>';
    }
    h+='</tbody></table>';
    $('inst-table').innerHTML=h;
  }catch(e){ toast(e.message,true); }
}
async function doCreateInstance(){
  const scene=$('ni-scene').value.trim();
  if(!scene) return toast('请填场景名',true);
  if(!confirm('确认新建实例「'+scene+'」？将克隆 0.47.0 portable（site-packages 走 NTFS 硬链接共享，物理占用约 0.17GB）。')) return;
  const body={scene};
  if($('ni-port').value.trim()) body.port=parseInt($('ni-port').value,10);
  if($('ni-repo').value.trim()) body.repo=$('ni-repo').value.trim();
  try{
    const d=await api('/api/instances/create',body);
    startJob(d.job);
    setTimeout(loadInstances, 2000);
  }catch(e){ toast(e.message,true); }
}
async function doStartInstance(id, restart){
  if(id==='inst-default'){
    const ok=await askConfirm('警告：启动基准目录实例',
      '<span class="warn">inst-default 指向 ComfyUI 基准目录（clone_source），不应作为日常工作目录。</span><br>'+
      '基准目录用于克隆/升级新实例；直接启动它可能与实例共用文件、造成混淆。<br><br>'+
      '若确需启动（例如验证基准版本），请确认端口 8188 未被占用，并避免在其中保存工作流/模型。');
    if(!ok) return;
  }
  try{
    if(restart){ await api('/api/instances/stop',{id}); await new Promise(r=>setTimeout(r,600)); }
    const d=await api('/api/instances/start',{id});
    startJob(d.job, ()=>loadInstances());
  }catch(e){ toast(e.message,true); }
}
async function doStopInstance(id){
  try{
    const d=await api('/api/instances/stop',{id});
    startJob(d.job);
    setTimeout(loadInstances, 1500);
  }catch(e){ toast(e.message,true); }
}
async function doPreviewUpgrade(){
  const id=$('up-instance').value;
  if(!id) return toast('请先选择要升级的实例',true);
  try{
    const d=await api('/api/instances/upgrade/preview',{id});
    const p=d.preview;
    const changed=p.changed||[];
    let h='版本：'+(p.before||'未知')+' → <b>'+(p.after||'未知')+'</b><br>';
    h+='将新增核心项：'+(p.added||[]).join('、')+'<br>';
    h+='将同步核心项：'+(changed.length?changed.slice(0,40).join('、')+(changed.length>40?' 等 '+changed.length+' 项':''):'无变化')+'<br>';
    h+='保留不碰：'+(p.preserved||[]).join('、')+'<br>';
    if(p.removed&&p.removed.length) h+='<span class="warn">基准已移除、将从实例删除的核心项：'+p.removed.join('、')+'</span><br>';
    h+='<span style="color:#889">这是预览，未改动任何文件。执行前会自动备份到 .upgrade/。</span>';
    $('up-preview').innerHTML=h;
  }catch(e){ toast(e.message,true); }
}
async function doUpgradeInstance(){
  const id=$('up-instance').value;
  if(!id) return toast('请先选择要升级的实例',true);
  const ok=await askConfirm('确认升级实例',
    '将用基准目录的 ComfyUI 核心文件升级该实例。<br>自定义节点/模型/工作流/<b>用户数据将保留</b>，替换项会先备份到 <code>.upgrade/</code>。<br><span class="warn">实例须处于停止状态。</span>');
  if(!ok) return;
  try{
    const d=await api('/api/instances/upgrade',{id});
    startJob(d.job, r=>{
      const res=r.result||r;
      if(res.error) return toast(res.error,true);
      toast('升级完成：'+(res.before||'?')+' → '+(res.after||'?'));
      $('up-preview').innerHTML='升级完成。备份：<code>'+esc(res.backup||'')+'</code><br>核心变更 '+((res.changed||[]).length)+' 项，新增 '+((res.added||[]).length)+' 项，删除 '+((res.removed||[]).length)+' 项。';
      loadInstances();
    });
  }catch(e){ toast(e.message,true); }
}
async function doRemoveInstance(id){
  if(!confirm('从注册表移除该实例？不会删除实例目录。')) return;
  try{ await api('/api/instances/remove',{id}); toast('已移除'); loadInstances(); }
  catch(e){ toast(e.message,true); }
}
async function doMountRepo(id){
  try{
    const d=await api('/api/instances/mount-repo',{id});
    startJob(d.job);
    toast('已提交挂载仓库任务');
  }catch(e){ toast(e.message,true); }
}
async function loadProxyDefaults(){
  try{
    const d=await api('/api/instances');
    const def=d.defaults||{};
    $('px-dl').value=def.download_proxy||'';
    $('px-api').value=def.api_proxy||'';
    $('px-result').textContent='当前全局默认：下载 '+(def.download_proxy||'（未设）')+' · API '+(def.api_proxy||'（未设）');
  }catch(e){ toast(e.message,true); }
}
async function saveProxyDefaults(){
  try{
    const d=await api('/api/proxy/defaults',{download_proxy:$('px-dl').value.trim(),api_proxy:$('px-api').value.trim()});
    $('px-result').textContent='已保存：下载 '+(d.defaults.download_proxy||'（未设）')+' · API '+(d.defaults.api_proxy||'（未设）');
    toast('代理默认值已保存');
    loadInstances();
  }catch(e){ toast(e.message,true); }
}

// ---------- ⑫ 节点注册表 ----------
// esc() is defined at line ~165 (shared by launcher / logs panels).
let nodeData=null;
async function loadNodes(){
  try{
    const d=await api('/api/nodes'); nodeData=d.result||{};
    // source dropdown: asset-old + every registered instance (reuse nodeData.instances)
    const sel=$('node-source'); const cur=sel.value||'asset-old';
    const oldCount=(nodeData.compare||{}).asset_total||0;
    sel.innerHTML='<option value="asset-old">资产源 -old'+(oldCount?'（'+oldCount+' 个已登记）':'')+'</option>'+
      (nodeData.instances||[]).map(i=>'<option value="'+esc(i.id)+'">实例 '+esc(i.name)+'（'+esc(i.scene||'')+'）</option>').join('');
    sel.value=[...sel.options].some(o=>o.value===cur)?cur:'asset-old';
    const cmp=nodeData.compare||{}, scans=nodeData.last_scan||{};
    const scanLines=Object.entries(scans).map(([k,v])=>esc(v.label||k)+'：'+v.count+' 个（'+esc(v.time)+'）').join('　·　')||'尚未扫描';
    $('node-summary').textContent='已登记 '+cmp.total+' 个节点（已装 '+cmp.installed_total+' / 资产源 '+cmp.asset_total+'）　·　最近扫描：'+scanLines;
    const ns=nodeData.nodes||[];
    let h='<table><thead><tr><th>节点名</th><th>来源</th><th>版本 / commit</th><th>git 地址</th><th>依赖数</th><th>验证</th><th>操作</th></tr></thead><tbody>';
    for(const n of ns){
      const v=[n.version,n.commit].filter(Boolean).join(' / ')||'—';
      const ok=n.verified===true?'<span class="badge ok">已验证</span>':n.verified===false?'<span class="badge err">不兼容</span>':'<span class="badge">未验证</span>';
      const src=esc(n.source_label||n.source||'');
      h+='<tr><td><b>'+esc(n.name)+'</b></td><td>'+src+'</td><td>'+esc(v)+'</td><td style="max-width:260px;word-break:break-all">'+esc(n.git||'本地/未知')+'</td><td>'+(n.requirements||[]).length+'</td><td>'+ok+'</td><td><button class="btn" onclick="doVerifyNode(\''+esc(n.name).replace(/'/g,"\\'")+'\',true)">标兼容</button> <button class="btn" onclick="doVerifyNode(\''+esc(n.name).replace(/'/g,"\\'")+'\',false)">标不兼容</button></td></tr>';
    }
    h+='</tbody></table>';
    $('node-table').innerHTML=h||'<div class="notice">还没有登记节点。点击「扫描并登记」开始。</div>';
    let ch='';
    const conflicts=nodeData.conflicts||[];
    if(conflicts.length){
      ch='<div class="notice err">发现 '+conflicts.length+' 处依赖冲突：</div><table><thead><tr><th>依赖包</th><th>原因</th><th>节点 A</th><th>节点 B</th></tr></thead><tbody>';
      for(const c of conflicts) ch+='<tr><td><b>'+esc(c.package)+'</b></td><td>'+esc(c.reason)+'</td><td>'+esc(c.a.who||c.a.node)+' '+esc(c.a.spec)+'</td><td>'+esc(c.b.who||c.b.node)+' '+esc(c.b.spec)+'</td></tr>';
      ch+='</tbody></table>';
    } else if(ns.length){ ch='<div class="notice">当前登记的节点间未发现明显依赖冲突。</div>'; }
    if(!$('node-conflicts')){ const d2=document.createElement('div'); d2.id='node-conflicts'; $('node-table').after(d2); }
    $('node-conflicts').innerHTML=ch;
  }catch(e){ toast(e.message,true); }
}
async function doScanNodes(){
  const src=$('node-source').value;
  let root;
  if(src==='asset-old') root='D:\\Ai\\ComfyUI_windows_portable-old';
  else {
    const found=(nodeData?.instances||[]).find(i=>i.id===src);
    root=found?.path||'';
  }
  if(!root) return toast('找不到该来源的路径',true);
  if(!confirm('扫描 '+root+' 的 custom_nodes 并登记？只读取元数据，不安装或改动节点。')) return;
  try{
    const d=await api('/api/nodes/scan',{root,source:src,label:src==='asset-old'?'资产源 -old':(nodeData?.instances||[]).find(i=>i.id===src)?.name||src});
    startJob(d.job, ()=>{ loadNodes(); });
  }catch(e){ toast(e.message,true); }
}
async function doVerifyNode(name,verified){
  try{ await api('/api/nodes/verify',{name,verified,note:''}); toast(verified?'已标记为兼容 0.47.0':'已标记为不兼容'); loadNodes(); }
  catch(e){ toast(e.message,true); }
}
async function doCheckReq(){
  const text=$('node-req').value;
  if(!text.trim()) return toast('请粘贴 requirements 内容',true);
  try{
    const d=await api('/api/nodes/check',{requirements:text,include_asset:$('node-req-asset').checked});
    const r=d.result||{};
    let h='<div class="notice '+(r.conflicts?.length?'err':'')+'">预判：'+esc(r.verdict)+'（解析 '+r.parsed.length+' 条依赖，冲突 '+r.conflicts.length+' 处）</div>';
    if(r.conflicts?.length){ h+='<table><thead><tr><th>依赖包</th><th>原因</th><th>对比</th></tr></thead><tbody>';
      for(const c of r.conflicts) h+='<tr><td>'+esc(c.package)+'</td><td>'+esc(c.reason)+'</td><td>'+esc((c.a.who||c.a.node)+' '+c.a.spec)+' ↔ '+esc((c.b.who||c.b.node)+' '+c.b.spec)+'</td></tr>';
      h+='</tbody></table>'; }
    $('node-check-result').innerHTML=h;
  }catch(e){ toast(e.message,true); }
}

// ---------- ⑬ 工作流库 ----------
let wfLibData = null;
async function loadWfLib(){
  try{
    const d = await api('/api/workflow-lib');
    wfLibData = d.result||{};
    const wfs = wfLibData.workflows||[];
    const scenes = wfLibData.scenes||{};
    $('wflib-meta').textContent = '共 '+wfLibData.total+' 个工作流';
    let sh='<div class="notice">场景分布：';
    for(const [s,n] of Object.entries(scenes)) sh+=' <span class="badge">'+esc(s)+' '+n+'</span> ';
    sh+='</div>';
    $('wflib-summary').innerHTML=sh;
    // source dropdown: asset-old + instances
    const insts=await api('/api/instances');
    const sel=$('wflib-source');
    const cur=sel.value||'asset-old';
    sel.innerHTML='<option value="asset-old">资产源 -old</option>'+
      (insts.instances||[]).map(i=>'<option value="'+esc(i.id)+'">实例 '+esc(i.name)+'</option>').join('');
    sel.value=cur;
    // source filter dropdown ("显示来源") — let the user focus on one scanned source
    const srcFilter=$('wflib-source-filter'); const srcOld=srcFilter.value||'asset-old';
    srcFilter.innerHTML='<option value="">全部来源</option>'+
      '<option value="asset-old">资产源 -old</option>'+
      (insts.instances||[]).map(i=>'<option value="'+esc(i.id)+'">实例 '+esc(i.name)+'</option>').join('');
    srcFilter.value=[...srcFilter.options].some(o=>o.value===srcOld)?srcOld:'';
    // filter + export scene selects
    const sceneNames=Object.keys(scenes);
    for(const id of ['wflib-filter','wflib-export-scene']){
      const s=$(id); const old=s.value;
      s.innerHTML=(id==='wflib-filter'?'<option value="">全部</option>':'')+
        sceneNames.map(sn=>'<option value="'+esc(sn)+'">'+esc(sn)+'</option>').join('');
      if(old && [...s.options].some(o=>o.value===old)) s.value=old;
    }
    // import instance select
    const imp=$('wflib-import-instance'); const impOld=imp.value;
    imp.innerHTML=(insts.instances||[]).map(i=>'<option value="'+esc(i.id)+'">'+esc(i.name)+'</option>').join('');
    if(impOld && [...imp.options].some(o=>o.value===impOld)) imp.value=impOld;
    renderWfLib();
  }catch(e){ toast(e.message,true); }
}
function renderWfLib(){
  if(!wfLibData) return;
  const filt=$('wflib-filter').value;
  const srcF=$('wflib-source-filter') ? $('wflib-source-filter').value : '';
  let list=wfLibData.workflows||[];
  if(srcF) list=list.filter(w=>w.source===srcF);
  if(filt) list=list.filter(w=>w.scene===filt);
  if(!list.length){ $('wflib-table').innerHTML='<div class="notice">该来源下暂无工作流（若刚切换来源请先重新扫描）。</div>'; return; }
  let h='<table><thead><tr><th>名称</th><th>场景</th><th>来源</th><th>模型依赖</th><th>节点包</th><th>操作</th></tr></thead><tbody>';
  for(const w of list){
    const models=(w.models||[]).length, pkgs=(w.node_packages||[]).length;
    h+='<tr><td title="'+esc(w.rel)+'">'+esc(w.name)+'</td>'+
       '<td><select onchange="doSetScene(\''+esc(w.id)+'\',this.value)">'+
         ['H3视频','Qwen图像','TTS语音','音乐','杂项'].map(sn=>'<option'+(sn===w.scene?' selected':'')+'>'+esc(sn)+'</option>').join('')+
       '</select></td>'+
       '<td>'+esc(w.source_label||w.source)+'</td>'+
       '<td>'+models+' 个'+(w.model_dirs?.length?' / '+w.model_dirs.length+' 目录':'')+'</td>'+
       '<td>'+pkgs+' 个</td>'+
       '<td><button class="btn" onclick="doWfSnapshot(\''+esc(w.id)+'\')">快照</button> '+
           '<button class="btn" onclick="doWfResolve(\''+esc(w.id)+'\')">解析模型</button> '+
           '<button class="btn" onclick="doWfRestoreDialog(\''+esc(w.id)+'\')">回滚</button></td></tr>';
  }
  h+='</tbody></table>';
  $('wflib-table').innerHTML=h;
}
async function doScanWfLib(){
  const src=$('wflib-source').value;
  let root, label;
  if(src==='asset-old'){ root='D:\\Ai\\ComfyUI_windows_portable-old'; label='资产源 -old'; }
  else { const inst=(await api('/api/instances')).instances.find(i=>i.id===src); root=inst?.path||''; label=inst?.name||src; }
  if(!root) return toast('找不到该来源路径',true);
  if(!confirm('扫描 '+root+' 的工作流并登记到目录？只读取，不改动原文件。')) return;
  try{
    const d=await api('/api/workflow-lib/scan',{root,source:src,label});
    startJob(d.job, ()=>{
      toast('扫描完成，已刷新工作流清单');
      loadWfLib().then(()=>{
        // focus the list on the source just scanned so empty sources are obvious
        if($('wflib-source-filter')){ $('wflib-source-filter').value=src; renderWfLib(); }
      });
    });
  }
  catch(e){ toast(e.message,true); }
}
async function doSetScene(id,scene){
  try{ await api('/api/workflow-lib/scene',{id,scene}); toast('已归到 '+scene); loadWfLib(); }
  catch(e){ toast(e.message,true); }
}
async function doWfResolve(id){
  const mp=prompt('模型目录绝对路径（用于解析该工作流引用的模型）：','D:\\Ai\\ComfyUI_windows_portable\\ComfyUI\\models');
  if(!mp) return;
  try{ const r=(await api('/api/workflow-lib/resolve-models',{id,models_path:mp})).result;
    toast('解析完成：命中 '+r.found.length+'、缺失 '+r.missing.length+(r.missing.length?'：'+r.missing.join(', '):''));
  }catch(e){ toast(e.message,true); }
}
async function doWfSnapshot(id){
  try{ const r=(await api('/api/workflow-lib/snapshot',{id})).result; toast('已创建快照（第 '+r.count+' 份）'); }
  catch(e){ toast(e.message,true); }
}
async function doWfRestoreDialog(id){
  try{ const snaps=(await api('/api/workflow-lib/snapshots?id='+encodeURIComponent(id))).snapshots||[];
    if(!snaps.length) return toast('该工作流还没有快照',true);
    const txt=snaps.map((s,i)=>i+': '+s.time+' ('+s.sha256+')').join('\n');
    const ans=prompt('选择要恢复的快照序号：\n'+txt,'0');
    if(ans===null) return;
    const idx=parseInt(ans,10);
    if(isNaN(idx)) return toast('序号无效',true);
    const r=(await api('/api/workflow-lib/restore',{id,index:idx})).result;
    toast('已恢复到：'+r.restored);
  }catch(e){ toast(e.message,true); }
}
async function doExportScene(){
  const scene=$('wflib-export-scene').value; if(!scene) return toast('请先选择场景',true);
  try{ const r=(await api('/api/workflow-lib/export',{scene})).result;
    $('wflib-io-result').innerHTML='<div class="notice">已导出 '+r.count+' 个工作流到 <code>'+esc(r.file)+'</code></div>';
  }catch(e){ toast(e.message,true); }
}
async function doImportBundle(){
  const zip=$('wflib-import-zip').value.trim(); const inst=$('wflib-import-instance').value;
  if(!zip||!inst) return toast('请填 zip 路径并选择目标实例',true);
  if(!confirm('导入到实例 '+inst+'？将把 zip 中的工作流写入该实例的 workflows 目录。')) return;
  try{ const r=(await api('/api/workflow-lib/import',{zip_path:zip,instance_id:inst})).result;
    $('wflib-io-result').innerHTML='<div class="notice">已导入 '+r.added.length+' 个工作流到 <code>'+esc(r.base)+'</code></div>';
  }catch(e){ toast(e.message,true); }
}

// ---------- ⑭ SSD 共享池 ----------
let ssdStatus = null;
async function loadSsdPool(){
  try{
    const d = await api('/api/ssd-pool');
    const s = d.result || {};
    ssdStatus = s;
    $('ssd-status').innerHTML = '池目录 <code>'+esc(s.pool||'未配置')+'</code> · 来源 <code>'+esc(s.repo||'未配置')+'</code> · '+
      '已用 <b>'+esc(s.used_gb)+' GB</b> / 上限 '+esc(s.limit_gb)+' GB ('+esc(s.pct)+'%) · 剩余 '+esc(s.free_gb)+' GB · 文件 '+esc(s.files)+' 个'+
      (s.exists?'':' <span style="color:#e6a23c">（池目录尚不存在，升温首个模型时自动创建）</span>');
    $('ssd-bar').style.width = Math.min(100, s.pct||0)+'%';
    // mounted instances: show clearly which instances already have the ssd_pool section
    const mounted = s.mounted_instances || [];
    const insts = (await api('/api/instances')).instances || [];
    const nameById = {}; insts.forEach(i=>nameById[i.id]=i.name);
    const mEl = $('ssd-mounted');
    if(mounted.length){
      mEl.className = 'notice ok';
      mEl.innerHTML = '<b>已挂载 SSD 池的实例（'+mounted.length+'）：</b> '+
        mounted.map(id=>'<span class="badge ssd">'+esc(nameById[id]||id)+'</span>').join(' ')+
        '<br><span style="font-size:12px">这些实例的 extra_model_paths.yaml 已含 ssd_pool 段，重启实例后生效。</span>';
    } else {
      mEl.className = 'notice';
      mEl.textContent = '当前还没有实例挂载 SSD 池。选中上方实例并点「挂载 SSD 池」即可。';
    }
    const sel = $('ssd-instance'); const old = sel.value;
    sel.innerHTML = insts.map(i=>'<option value="'+esc(i.id)+'">'+esc(i.name)+(mounted.includes(i.id)?'（已挂载）':'')+'</option>').join('');
    if(old && [...sel.options].some(o=>o.value===old)) sel.value = old;
    // show the selected instance's yaml path next to the manual-LLM tip
    const ypEl = $('ssd-llm-yamlpath');
    if(ypEl){
      const rec = insts.find(i=>i.id===sel.value);
      ypEl.textContent = rec ? (rec.path.replace(/\\/g,'/').replace(/\/+$/,'')+'/ComfyUI/extra_model_paths.yaml') : '—';
      sel.onchange = ()=>{ const r=insts.find(i=>i.id===sel.value); ypEl.textContent=r?(r.path.replace(/\\/g,'/').replace(/\/+$/,'')+'/ComfyUI/extra_model_paths.yaml'):'—'; };
    }
    // category dropdown from YAML categories present as candidates
    const promoted = s.promoted || [];
    $('ssd-promoted').innerHTML = promoted.length
      ? '<table><thead><tr><th>相对路径</th><th>大小 GB</th><th>升温时间</th><th>操作</th></tr></thead><tbody>'+
        promoted.map(e=>'<tr><td>'+esc(e.rel)+'</td><td>'+esc(e.size_gb)+'</td><td>'+esc(e.time)+'</td><td>'+
          (e.exists?'<button class="btn" onclick="doSsdDemote(\''+esc(e.rel)+'\')">卸载</button>':'<span style="color:#e6a23c">文件缺失</span>')+'</td></tr>').join('')+
        '</tbody></table>'
      : '<div class="notice">池中还没有模型。点「列出可升温模型」选择热点模型升温。</div>';
  }catch(e){ $('ssd-status').textContent = '读取失败：'+e.message; }
}
async function loadSsdCandidates(){
  try{
    const cat = $('ssd-cat') ? $('ssd-cat').value : '';
    const d = await api('/api/ssd-pool/candidates?category='+encodeURIComponent(cat));
    const r = d.result || {};
    if(r.error){ $('ssd-candidates').innerHTML='<div class="notice">'+esc(r.error)+'</div>'; return; }
    const models = r.models || [];
    // fill category select once
    const csel = $('ssd-cat'); const oldc = csel.value;
    const cats = [...new Set(models.map(m=>m.category))].sort();
    csel.innerHTML = '<option value="">全部</option>'+cats.map(c=>'<option value="'+esc(c)+'">'+esc(c)+'</option>').join('');
    if(oldc && [...csel.options].some(o=>o.value===oldc)) csel.value = oldc;
    const shown = models.slice(0, 200);
    $('ssd-candidates').innerHTML = '<div class="notice">共 '+models.length+' 个模型'+(models.length>shown.length?'，仅显示最大的 '+shown.length+' 个':'')+'。点击升温会复制到 SSD 池，不删除 E 盘源文件。</div>'+
      '<table><thead><tr><th>模型</th><th>类别</th><th>大小 GB</th><th>操作</th></tr></thead><tbody>'+
      shown.map(m=>'<tr><td title="'+esc(m.rel)+'">'+esc(m.name)+'</td><td>'+esc(m.category)+'</td><td>'+esc(m.size_gb)+'</td><td>'+
        (m.in_pool?'<span class="badge">已在池</span>':'<button class="btn" onclick="doSsdPromote(\''+esc(m.rel)+'\')">升温</button>')+'</td></tr>').join('')+
      '</tbody></table>';
  }catch(e){ $('ssd-candidates').innerHTML='<div class="notice">读取失败：'+esc(e.message)+'</div>'; }
}
async function doSsdPromote(rel){
  if(!confirm('把 '+rel+' 从仓库复制到 SSD 池？E 盘源文件保留不动。')) return;
  try{ const d=await api('/api/ssd-pool/promote',{rel}); startJob(d.job,()=>{toast('升温完成');loadSsdPool();loadSsdCandidates();}); }
  catch(e){ toast(e.message,true); }
}
async function doSsdDemote(rel){
  if(!confirm('从 SSD 池卸载 '+rel+'？仅删除池中副本，E 盘源文件不受影响。')) return;
  try{ const d=await api('/api/ssd-pool/demote',{rel}); startJob(d.job,()=>{toast('卸载完成');loadSsdPool();loadSsdCandidates();}); }
  catch(e){ toast(e.message,true); }
}
async function doSsdMount(){
  const iid=$('ssd-instance').value; if(!iid) return toast('请先选择实例',true);
  if(!confirm('给该实例挂载 SSD 池？会修改其 extra_model_paths.yaml，重启实例后生效。')) return;
  try{ const d=await api('/api/ssd-pool/mount',{id:iid}); startJob(d.job,()=>{
    toast('挂载完成，重启实例生效');
    $('ssd-mount-result').innerHTML='<div class="notice ok">已给实例挂载 SSD 池，重启该实例后生效。</div>';
    loadSsdPool();
  }); }
  catch(e){ toast(e.message,true); }
}
async function doSsdUnmount(){
  const iid=$('ssd-instance').value; if(!iid) return toast('请先选择实例',true);
  if(!confirm('从该实例卸载 SSD 池挂载？')) return;
  try{ const d=await api('/api/ssd-pool/unmount',{id:iid}); startJob(d.job,()=>{
    toast('已卸载挂载');
    $('ssd-mount-result').innerHTML='<div class="notice">已从该实例卸载 SSD 池挂载。</div>';
    loadSsdPool();
  }); }
  catch(e){ toast(e.message,true); }
}

// init
prefill();
loadQuickPaths();
