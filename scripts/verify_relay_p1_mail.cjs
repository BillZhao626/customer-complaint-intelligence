const assert = require('node:assert/strict');
const { mkdir, readFile, writeFile } = require('node:fs/promises');
const { join } = require('node:path');
const { chromium } = require(process.env.RELAY_PLAYWRIGHT || 'playwright-core');

const [, , port, state, output] = process.argv;
const origin = 'http://127.0.0.1:' + port;

// Project-authored mail. Neither subject nor body is in the source casebooks.
const inbound = {
  subject: 'Is the lamp already on its way?',
  body: "Hi, just checking on my reading lamp (RJT-307). I haven't had a shipping email yet. Has it gone out?",
};
const followup = 'Thanks. Does the lamp come with a power cable? I want to make sure I have what I need when it gets here.';

async function run() {
  const keys = JSON.parse(await readFile(join(state, 'staff-access.json'), 'utf8'));
  await mkdir(output, {recursive: true});
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  const context = await browser.newContext({viewport:{width:1440,height:1000},locale:'zh-CN',timezoneId:'Asia/Shanghai'});
  const page = await context.newPage();
  page.setDefaultTimeout(16000);
  const report = {origin, browser: browser.version(), errors: [], external: [], input: inbound};
  page.on('pageerror', error => report.errors.push(error.message));
  await context.route('**/*', route => {
    if (new URL(route.request().url()).origin === origin) return route.continue();
    report.external.push(new URL(route.request().url()).origin);
    return route.abort();
  });
  const button = (p, name) => p.getByRole('button', {name, exact:true});
  const shot = name => page.screenshot({path:join(output,name+'.png'), animations:'disabled'});

  async function caseFrom(path, click) {
    const wait = page.waitForResponse(r => r.url().endsWith(path) &&
      r.request().method() === 'POST', {timeout: 100000});
    await click();
    const response = await wait;
    const detail = await response.json();
    assert.equal(response.status(), 200, JSON.stringify(detail).slice(0, 200));
    return detail;
  }

  try {
    await page.goto(origin+'/staff/');
    await page.getByLabel('访问码').fill(keys.staff);
    await button(page,'进入工作台').click();
    await page.getByLabel('新建真实分析').click();
    const dialog = page.getByRole('dialog', {name:'新建真实分析'});
    await dialog.getByLabel('新分析主题').fill(inbound.subject);
    await dialog.getByLabel('新分析正文').fill(inbound.body);
    await dialog.getByLabel('关联模拟订单').waitFor();
    await dialog.getByRole('checkbox').check();
    await shot('01-new-mail');
    const path = '/api/p5b5r2/live';
    const saved = await caseFrom(path, () => button(dialog,'开始一次真实分析').click());
    const trace = saved.run_trace.metadata.relay_pilot;
    report.saved = {case_id:saved.case_id, draft:saved.draft, gate:saved.quality, trace};
    assert.equal(trace.input_scope,'staff_attested_sandbox');
    assert.equal(trace.bound_order,'RJT-307');
    assert.equal(trace.service_facts[0].value,'processing');
    assert.ok(trace.reply_run.body_deltas > 0);
    assert.equal(trace.output_issue,null);
    assert.equal(saved.draft.body,trace.reply);
    assert.match(trace.reply,/prepar|not (?:yet )?shipped|hasn.t shipped/i);
    await page.getByRole('heading',{name:inbound.subject,exact:true}).waitFor();
    await shot('02-real-draft');
    await button(page,'审核回复').click();
    const review = page.getByRole('dialog',{name:'审核当前回复'});
    for (const label of ['事实与证据一致','权限、费用和隐私正确','已覆盖客户诉求和最新要求']) {
      await review.getByLabel(label).check();
    }
    await review.getByLabel('审核理由').fill('已核对该订单目前备货、未发运，草稿无发货承诺。');
    await button(review,'确认审核').click();
    await button(page,'本地模拟发送').click();
    await page.getByText('已有本地模拟回执，可在详情查看',{exact:true}).waitFor();
    const savedReceipt = await page.request.get(origin+'/api/p5b5r2/cases/'+saved.case_id);
    const sent = await savedReceipt.json();
    report.receipt = sent.receipt;
    assert.equal(sent.state,'simulated_sent');
    assert.ok(sent.receipt);
    await shot('03-reviewed-receipt');

    const followButton = button(page,'添加客户续信');
    await followButton.waitFor();
    {
      await followButton.click();
      const more = page.getByRole('dialog',{name:'处理会话'});
      await more.getByLabel('客户续信',{exact:true}).fill('Synthetic contact fixture: bad@example.invalid');
      await more.getByRole('checkbox').check();
      const refused = page.waitForResponse(r => r.url().endsWith('/cases/'+saved.case_id+'/followup'));
      await button(more,'分析并保存真实续信').click();
      assert.equal((await refused).status(),422);
      await more.getByRole('alert').waitFor();
      await more.getByLabel('客户续信',{exact:true}).fill(followup);
      const child = await caseFrom('/cases/'+saved.case_id+'/followup',
        () => button(more,'分析并保存真实续信').click());
      const childTrace = child.run_trace.metadata.relay_pilot;
      report.followup = {input:followup, draft:child.draft, gate:child.quality, trace:childTrace};
      assert.equal(childTrace.bound_order,'RJT-307');
      assert.ok(childTrace.service_facts.length > 0 && childTrace.service_facts.every(f=>f.key==='product'));
      assert.match(child.draft.body,/USB.C/i);
      await page.getByText(followup,{exact:true}).waitFor();
      await shot('04-mail-followup');
    }
    report.status = !report.errors.length && !report.external.length ? 'passed' : 'partial';
  } catch (error) {
    report.status = 'partial';
    report.failure = error.message;
    await shot('mail-failure');
  } finally {
    await writeFile(join(output,'MAIL_BROWSER.json'),JSON.stringify(report,null,2));
    await browser.close();
  }
  console.log(report.status,report.failure || Object.keys(report));
  if (report.status !== 'passed') process.exitCode = 1;
}
run().catch(error => { console.error(error.message); process.exitCode = 1; });
