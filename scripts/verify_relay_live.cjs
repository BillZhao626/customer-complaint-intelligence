const assert = require('node:assert/strict');
const { mkdir, readFile, writeFile } = require('node:fs/promises');
const { join } = require('node:path');
const { chromium } = require(process.env.RELAY_PLAYWRIGHT || 'playwright-core');

const [, , port, state, casebook, output, ...only] = process.argv;
const selected = id => !only.length || only.includes(id);
const origin = 'http://127.0.0.1:' + port;
const wait = ms => new Promise(resolve=>setTimeout(resolve,ms));
const button = (p,name) => p.getByRole('button',{name,exact:typeof name==='string'});

async function run() {
  const {cases} = JSON.parse(await readFile(casebook,'utf8'));
  const lookup = new Map(cases.filter(row=>row.rights.provider===true).map(row=>[row.id,row]));
  const keys = JSON.parse(await readFile(join(state,'staff-access.json'),'utf8'));
  await mkdir(output,{recursive:true});
  const browser = await chromium.launch({channel:'msedge',headless:true});
  const report = {origin, browser:browser.version(), paths:{}, errors:[], external:[]};

  async function page(width=1440,height=980) {
    const context = await browser.newContext({viewport:{width,height},locale:'zh-CN',timezoneId:'Asia/Shanghai'});
    await context.route('**/*', route=>{
      if(new URL(route.request().url()).origin===origin) return route.continue();
      report.external.push(route.request().url());
      return route.abort();
    });
    const p = await context.newPage();
    p.setDefaultTimeout(16000);
    p.on('pageerror',err=>report.errors.push(err.message));
    return p;
  }
  async function capture(p,name) {
    await p.screenshot({path:join(output,name+'.png'),animations:'disabled'});
  }
  async function get(p,path) {
    const r=await p.request.get(origin+path);
    assert.equal(r.status(),200,path);
    return r.json();
  }
  const snap = p=>get(p,'/api/customer/session');
  async function unlock(p,role) {
    await p.goto(origin+'/'+role+'/');
    await p.getByLabel('访问码').fill(keys[role]);
    await button(p,'进入工作台').click();
  }
  async function choose(p,id) {
    await p.locator('.m2-order-control > button').click();
    await p.locator('.m2-order-pop').getByRole('button',{name:new RegExp(id)}).click();
    for(let i=0;i<35;i++){
      if((await snap(p)).state.object===id) return;
      await wait(100);
    }
    throw new Error('Unable to bind the demo order');
  }
  async function chat(p,id) {
    const row=lookup.get(id);
    await p.goto(origin+'/customer/');
    await p.getByRole('textbox',{name:'输入消息'}).waitFor();
    await choose(p,row.order_id);
    const turns=[];
    for (const text of row.turns) {
      const before=await snap(p);
      await p.getByRole('textbox',{name:'输入消息'}).fill(text);
      await button(p,'发送').click();
      let current, events, reply;
      for(let i=0;i<420;i++){
        current=await snap(p);
        events=current.events.filter(e=>e.seq>before.cursor);
        reply=events.findLast(e=>e.author==='assistant');
        if(reply&&!current.state.busy)break;
        await wait(220);
      }
      assert.ok(reply&&!current.state.busy,id);
      assert.equal(reply.source,'model',id);
      assert.equal(reply.object,row.order_id,id);
      assert.ok(!events.some(e=>e.kind==='business_request'),id);
      turns.push({text,reply,events,route:current.state.route,intent:current.state.intent,session:current.session});
    }
    await capture(p,id+'-customer');
    report.paths[id]={order:row.order_id,turns};
    return p;
  }
  async function mail(p,id) {
    const row=lookup.get(id);
    await p.getByRole('heading',{name:'收件箱',exact:true}).waitFor();
    await p.getByLabel('新建真实分析').click();
    const dialog=p.getByRole('dialog',{name:'新建真实分析'});
    await dialog.getByRole('textbox',{name:'新分析主题'}).fill(row.subject);
    await dialog.getByRole('textbox',{name:'新分析正文'}).fill(row.turns.join('\n'));
    await dialog.getByRole('checkbox').check();
    const response=p.waitForResponse(r=>r.url().endsWith('/api/p5b5r2/live')&&r.request().method()==='POST',{timeout:110000});
    await button(dialog,'开始一次真实分析').click();
    const raw=await response;
    assert.equal(raw.status(),200,id);
    const saved=await raw.json();
    await p.getByRole('heading',{name:row.subject,exact:true}).waitFor();
    const draft=await p.getByRole('textbox',{name:'回复草稿'}).inputValue();
    assert.equal(draft,saved.draft.body);
    const trace=saved.run_trace.metadata.relay_pilot;
    assert.ok(trace.reply_run?.body_deltas>0,id);
    assert.ok(trace.analysis_run?.tool_args,id);
    report.paths[id]={input:row.turns,subject:row.subject,case_id:saved.case_id,reply:draft,trace,
                      approval:saved.state,quality:saved.quality.status};
    await capture(p,id+'-mail');
    await p.reload();
  }
  const record=(id,error)=>{report.paths[id]={...report.paths[id],failure:String(error).slice(0,420)};};
  try {
    const staff=await page(), desktop=await page(), narrow=await page(392,844);
    await unlock(staff,'staff');
    for (const id of ['D03','D04','R01'].filter(selected)) {
      try{await mail(staff,id);}catch(error){record(id,error);await staff.reload();}
    }
    for (const [p,id] of [[desktop,'D02'],[narrow,'R02'],[desktop,'R03']].filter(([,k])=>selected(k))) {
      try{await chat(p,id);}catch(error){record(id,error);}
    }
    if (selected('D08')) try {
      const p=await chat(desktop,'D08');
      assert.match(report.paths.D08.turns[0].reply.text,/退货|退款/);
      await button(p,'确认并登记核查').click();
      const card=p.getByRole('region',{name:'核查申请'});
      await card.waitFor();
      const event=(await snap(p)).events.find(e=>e.kind==='business_request');
      const request=await get(p,'/api/customer/requests/'+event.business.request_id);
      assert.equal(request.status,'received');
      await capture(p,'D08-store-receipt');
      await button(staff,'客户聊天').click();
      await staff.locator('.b5-conversations').getByRole('button',{name:/针织衫/}).first().click();
      await button(staff,'接手会话').click();
      await button(staff,'核对本地记录').click();
      await staff.getByRole('heading',{name:'核查结果'}).waitFor();
      await card.getByRole('button',{name:'查看核查进度'}).click();
      await card.getByText('客服正在核查',{exact:true}).waitFor();
      await capture(p,'D08-store-progress');
      await button(staff,'带入已核事实').click();
      await button(staff,'保存新版回复').click();
      await staff.getByText('版本 2 · 待审核',{exact:true}).waitFor();
      await staff.getByText('审核清单',{exact:true}).click();
      for(const label of ['事实和证据可核查','处理范围和权限正确','保留当前诉求及条件']) {
        await staff.getByLabel(label).check();
      }
      await button(staff,'审核当前版本').click();
      await button(staff,'回传至客户会话').click();
      await staff.getByText(/本地回复回执/).waitFor();
      const ticket=(await get(staff,'/api/chat-staff/tickets')).tickets.find(x=>x.label==='针织衫');
      const detail=await get(staff,'/api/chat-staff/tickets/'+ticket.id);
      assert.ok(detail.review.approved);
      assert.equal(detail.review.version,detail.receipt.version);
      assert.equal(detail.business.receipt_id,request.receipt_id);
      await p.locator('.m2-message.m2-staff').getByText(detail.draft.body,{exact:true}).waitFor();
      await capture(staff,'D08-staff-approved');
      await capture(p,'D08-customer-replied');
      const manager=await page();
      await unlock(manager,'management');
      await manager.getByRole('link',{name:'客户聊天',exact:true}).click();
      await manager.getByRole('heading',{name:'投诉事项来源'}).waitFor();
      const stats=await get(manager,'/api/research/chat-insights');
      const row=stats.members.find(x=>x.label==='针织衫'&&x.status==='replied');
      const linked=await get(manager,'/api/research/chat-insights/'+row.id);
      assert.equal(linked.receipt,detail.receipt.receipt_id);
      assert.equal(linked.resolved,false);
      await manager.locator('.research-member-list button').filter({hasText:row.id.slice(0,8)}).click();
      await manager.getByRole('dialog',{name:'聊天原话与证据'}).waitFor();
      await capture(manager,'D08-management-evidence');
      report.paths.D08.business={registered:request,staff:detail,management:linked};
    } catch(error) {record('D08',error);}
    report.status=!report.errors.length&&!report.external.length&&Object.values(report.paths).every(v=>!v.failure) ? 'passed':'partial';
  } finally {
    await writeFile(join(output,'LIVE_BROWSER.json'),JSON.stringify(report,null,2));
    await browser.close();
  }
  if(report.status!=='passed')process.exitCode=1;
  console.log(report.status,Object.fromEntries(Object.entries(report.paths).map(([k,v])=>[k,v.failure||'recorded'])));
}
run().catch(err=>{console.error(err.message);process.exitCode=1;});
