const assert = require('node:assert/strict');
const {mkdir, readFile, writeFile} = require('node:fs/promises');
const {join} = require('node:path');
const {chromium} = require(process.env.RELAY_PLAYWRIGHT || 'playwright-core');

const [, , port = '8792', state = '.local/p4/relay-portfolio', output = '.local/relay-browser'] = process.argv;
const origin = 'http://127.0.0.1:' + port;

// Project-authored fixtures for a deterministic browser regression.
const inputs = {
  A: '帆布包送到哪个自提点了？',
  'A-followup': '系统显示签收了吗？',
  B: '新买的圆领上衣标的是114，量起来只有108，穿得很紧。如果能换的话我想换 XL。',
  'B-followup': '先帮我看下 XL 库存和换货资格，能换我再决定，先不寄回。',
  D12: '这个款式 L 还有货吗？',
  REF: '这笔退款怎么还没到，帮我看看做到哪一步了？',
  PACK: '我拍了两双，收到一双，是不是少发了？',
  C: '针织衫拆开才看到袖口脱线，订单上的售后按钮点不开。如果还能换，我想换同款。',
};

async function main() {
  const keys = JSON.parse(await readFile(join(state,'staff-access.json'),'utf8'));
  await mkdir(output,{recursive:true});
  const browser = await chromium.launch({channel:'msedge',headless:true});
  const report = {browser:browser.version(), origin, paths:{}, errors:[], external:[]};
  const btn = (page,name)=>page.getByRole('button',{name,exact:true});
  async function page(viewport={width:1320,height:950}) {
    const context = await browser.newContext({viewport,timezoneId:'Asia/Shanghai'});
    await context.route('**/*', route=>{
      if (new URL(route.request().url()).origin === origin) return route.continue();
      report.external.push(route.request().url());
      return route.abort();
    });
    const p = await context.newPage();
    p.setDefaultTimeout(10000);
    p.on('pageerror',error=>report.errors.push(error.message));
    return p;
  }
  async function get(p,path) {
    const response=await p.request.get(origin+path);
    assert.equal(response.status(),200,path);
    return response.json();
  }
  const snap = p=>get(p,'/api/customer/session');
  const shot = (p,key)=>p.screenshot({path:join(output,key+'.png')});
  async function unlock(p, role) {
    await p.goto(origin+'/'+role+'/');
    await p.getByLabel('访问码').fill(keys[role]);
    await btn(p,'进入工作台').click();
  }
  async function choose(p,name) {
    const trigger = p.locator('.m2-order-control > button');
    await trigger.click();
    await p.locator('.m2-order-pop').getByRole('button',{name:new RegExp(name)}).click();
    await p.waitForFunction(label=>document.querySelector('.m2-order-control > button')?.textContent.includes(label),name);
  }
  async function send(p,id,{firstFact,screen}={}) {
    const before = await snap(p);
    const started = Date.now();
    if (before.state.live) throw new Error('Use an offline instance for this regression.');
    const replies = p.locator('.m2-message.m2-assistant');
    const count = await replies.count();
    await p.getByRole('textbox',{name:'输入消息'}).fill(inputs[id]);
    await p.getByRole('button',{name:/^发送/}).click();
    let firstRead = null;
    if (firstFact) {
      const card = p.locator('[data-fact="'+firstFact+'"]').last();
      await card.waitFor();
      firstRead = {seenAt:Date.now(), seq:Number(await card.getAttribute('data-seq')),
        text:await card.innerText(), snapshot:await snap(p)};
      if (screen) await shot(p,screen);
    }
    await replies.nth(count).waitFor({timeout:100000});
    const after = await snap(p);
    const events = after.events.filter(event=>event.seq>before.cursor);
    const reply = events.find(event=>event.kind==='message'&&event.author==='assistant');
    assert.ok(reply);
    if(firstRead) assert.ok(firstRead.seq<reply.seq);
    return {started, firstRead, finished:Date.now(), events, reply, state:after.state};
  }
  try {
    const c = await page(), staff=await page(), manager=await page(), mobile=await page({width:390,height:844});
    await c.goto(origin+'/customer/');
    await c.getByRole('heading',{name:'你好，有什么可以帮你？'}).waitFor();
    await shot(c,'00-customer-entry');
    assert.equal((await c.request.get(origin+'/api/chat-staff/tickets')).status(),403);
    await choose(c,'轻便帆布包');
    report.paths.delivery=await send(c,'A');
    assert.match(report.paths.delivery.reply.text,/西门自提点/);
    report.paths.deliveryFollowup=await send(c,'A-followup');
    assert.match(report.paths.deliveryFollowup.reply.text,/未签收|没有签收|还没签收/);
    await shot(c,'01-delivery');
    await choose(c,'圆领上衣');
    report.paths.measurement=await send(c,'B');
    await btn(c,'上传照片').waitFor();
    await shot(c,'02-evidence');
    const png=await c.evaluate(()=>{
      const canvas=document.createElement('canvas');canvas.width=24;canvas.height=24;
      const ctx=canvas.getContext('2d');ctx.fillStyle='#635bd3';ctx.fillRect(0,0,24,24);
      ctx.fillStyle='#fff';ctx.fillRect(3,11,18,2);return canvas.toDataURL('image/png').split(',')[1];
    });
    await c.getByLabel('选择照片').setInputFiles({name:'sandbox-swatch.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')});
    await btn(c,'确认并登记核查').waitFor();
    report.paths.progressive=await send(c,'B-followup',{firstFact:'eligibility',screen:'03-first-fact'});
    const factEvents = report.paths.progressive.events.filter(event=>event.kind==='service_fact');
    assert.deepEqual(factEvents.map(event=>event.fact.value),['eligible','unknown']);
    assert.ok(factEvents.every(event=>event.operation===factEvents[0].operation && event.object==='TOP-1158'));
    await shot(c,'04-eligibility-and-inventory');
    await btn(c,'修改诉求').click();
    await c.getByLabel('办理条件').fill('先核对资格和 XL 库存，未确认前不寄回');
    await btn(c,'保存修改').click();
    await choose(c,'轻便帆布包');
    assert.equal(await c.locator('[data-fact=inventory], [data-fact=eligibility]').count(),0);
    await choose(c,'圆领上衣');
    const confirmation = c.waitForResponse(r=>r.url().endsWith('/api/customer/operations')
      && r.request().method()==='POST' && r.request().postDataJSON()?.action==='confirm');
    await btn(c,'确认并登记核查').click();
    const confirmed = await confirmation;
    const requestBody = confirmed.request().postDataJSON();
    const replay = await c.request.post(origin+'/api/customer/operations',{headers:{Origin:origin},data:requestBody});
    assert.deepEqual(await replay.json(),await confirmed.json());
    await c.getByText('已登记本地核查，等待客服处理。',{exact:false}).waitFor();
    const businessEvent = (await snap(c)).events.find(e=>e.kind==='business_request');
    const registered = await get(c,'/api/customer/requests/'+businessEvent.business.request_id);
    assert.equal(registered.status,'received');
    assert.equal(registered.order_id,'TOP-1158');
    assert.match(registered.customer_condition,/先核对资格/);
    assert.equal((await staff.request.get(origin+'/api/customer/requests/'+registered.request_id)).status(),401);
    await shot(c,'04b-customer-store-request');
    await unlock(staff,'staff');
    await staff.getByRole('navigation',{name:'主导航'}).waitFor();
    await btn(staff,'客户聊天').click();
    await staff.locator('.b5-conversations').getByRole('button',{name:/圆领上衣/}).first().click();
    await btn(staff,'接手会话').click();
    await btn(staff,'核对本地记录').click();
    await staff.locator('.b5-copilot-content').filter({hasText:'无法确认 XL 是否有货'}).waitFor();
    await btn(staff,'带入已核事实').click();
    await btn(staff,'保存新版回复').click();
    await staff.locator('.b5-composer-top small').filter({hasText:'版本 2 · 待审核'}).waitFor();
    await staff.getByText('审核清单',{exact:true}).click();
    for (const label of ['事实和证据可核查','处理范围和权限正确','保留当前诉求及条件'])
      await staff.getByLabel(label).check();
    await btn(staff,'审核当前版本').click();
    await btn(staff,'回传至客户会话').waitFor();
    const approvedTicket = (await get(staff,'/api/chat-staff/tickets')).tickets.find(row=>row.label==='圆领上衣');
    const approved = await get(staff,'/api/chat-staff/tickets/'+approvedTicket.id);
    assert.equal(approved.workflow,'approved');
    assert.deepEqual([approved.review.approved,approved.review.version],[true,approved.version]);
    assert.equal('human_approved' in approved.quality,false);
    await btn(staff,'回传至客户会话').click();
    await staff.getByText('本地回复回执',{exact:false}).waitFor();
    const ticket = (await get(staff,'/api/chat-staff/tickets')).tickets.find(row=>row.label==='圆领上衣');
    report.paths.staff=await get(staff,'/api/chat-staff/tickets/'+ticket.id);
    assert.equal(report.paths.staff.workflow,'simulated_sent');
    assert.ok(report.paths.staff.receipt?.receipt_id);
    assert.equal(report.paths.staff.receipt.version,report.paths.staff.review.version);
    assert.equal(report.paths.staff.review.approved,true);
    const requestControl = c.getByRole('region',{name:'核查申请'});
    await requestControl.getByRole('button',{name:'查看核查进度'}).click();
    await requestControl.getByText('客服正在核查',{exact:true}).waitFor();
    report.paths.storeRequest = await get(c,'/api/customer/requests/'+registered.request_id);
    assert.equal(report.paths.storeRequest.receipt_id,registered.receipt_id);
    assert.equal(report.paths.storeRequest.status,'under_review');
    await c.locator('.m2-message.m2-staff').getByText(report.paths.staff.draft.body,{exact:true}).waitFor();
    const customerRecord = (await snap(c)).events.find(e=>e.receipt===report.paths.staff.receipt.receipt_id);
    assert.equal(customerRecord.object,report.paths.staff.object);
    assert.equal(customerRecord.text,report.paths.staff.draft.body);
    await shot(c,'05-customer-receipt');
    await shot(staff,'06-staff-review');
    await staff.getByRole('button',{name:'客服工作台',exact:true}).click();
    await staff.getByRole('heading',{name:'收件箱',exact:true}).waitFor();
    await staff.getByLabel('搜索会话').waitFor();
    await staff.reload();
    await staff.getByLabel('搜索会话').waitFor();
    await staff.getByLabel('新建真实分析').click();
    await staff.getByRole('dialog',{name:'新建真实分析'}).waitFor();
    assert.equal((await get(staff,'/api/p5b5r2/live/status')).enabled,false);
    await staff.getByLabel('关闭新分析').click();
    await shot(staff,'07-original-inbox');
    await mobile.goto(origin+'/customer/');
    await mobile.getByRole('heading',{name:'你好，有什么可以帮你？'}).waitFor();
    await choose(mobile,'圆领上衣');
    assert.equal((await mobile.request.get(origin+'/api/customer/requests/'+registered.request_id)).status(),404);
    report.paths.alternative=await send(mobile,'D12',{firstFact:'inventory'});
    assert.match(report.paths.alternative.firstRead.text,/L 无货.*XXL/s);
    assert.equal(report.paths.alternative.state.route,'direct');
    const layout = await mobile.evaluate(()=>({scroll:document.documentElement.scrollWidth,width:innerWidth}));
    assert.ok(layout.scroll<=layout.width);
    await shot(mobile,'08-narrow-alternative');
    await choose(mobile,'针织衫');
    report.paths.closed=await send(mobile,'C');
    await btn(mobile,'无法提供').click();
    await btn(mobile,'确认并登记核查').waitFor();
    await shot(mobile,'09-narrow-closed');
    await btn(mobile,'撤回待确认诉求').click();
    await mobile.getByText('已撤回待确认诉求，未创建本地核查登记。',{exact:false}).waitFor();
    await choose(c,'REF-4401');
    report.paths.refund=await send(c,'REF');
    assert.match(report.paths.refund.reply.text,/¥62\.00.*处理中/);
    await shot(c,'09b-refund-progress');
    await choose(c,'RJT-301');
    report.paths.partialShipment=await send(c,'PACK');
    assert.match(report.paths.partialShipment.reply.text,/×2.*发运记录关联 1 件/);
    await unlock(manager,'management');
    await manager.getByRole('link',{name:'客户聊天',exact:true}).click();
    await manager.getByRole('heading',{name:'投诉事项来源'}).waitFor();
    report.paths.management=await get(manager,'/api/research/chat-insights');
    const member=report.paths.management.members.find(row=>row.label==='圆领上衣'&&row.status==='replied');
    assert.ok(member);
    const same = await get(manager,'/api/research/chat-insights/'+member.id);
    assert.equal(same.ticket,ticket.id);
    assert.equal(same.receipt,report.paths.staff.receipt.receipt_id);
    assert.equal(same.resolved,false);
    report.paths.managementEvidence=same;
    assert.equal((await manager.request.get(origin+'/api/chat-staff/tickets')).status(),403);
    assert.equal((await manager.request.post(origin+'/api/chat-staff/tickets/'+ticket.id,
      {headers:{Origin:origin},data:{action:'simulate_send'}})).status(),403);
    await shot(manager,'10-management');
    await manager.locator('.research-member-list button').filter({hasText:member.id.slice(0,8)}).click();
    await manager.getByRole('dialog',{name:'聊天原话与证据'}).waitFor();
    assert.ok(await manager.getByRole('dialog').getByText(inputs.B,{exact:true}).count());
    await shot(manager,'11-management-evidence');
    assert.deepEqual(report.errors,[]);
    assert.deepEqual(report.external,[]);
    report.status='passed';
  } catch (error) {
    report.status='failed';
    report.failure=error.stack;
    throw error;
  } finally {
    await writeFile(join(output,'BROWSER.json'),JSON.stringify(report,null,2),'utf8');
    await browser.close();
  }
}

main().catch(error=>{process.stderr.write(error.stack+'\n');process.exitCode=1;});
