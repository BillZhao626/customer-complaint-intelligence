import React, {useEffect, useRef, useState} from 'react';

import {personalFit} from './relay-reading-scope';
import {LinkedReadings, readStatus, TurnLimits, type TurnLimit, type ExchangeContext, type ReplyStep} from './relay-linked-readings';

type Bucket = {key:string; label:string; count:number; ids:string[]};
type Repeat = {product_id:string; product:string; topic:string; orders:number; count:number; ids:string[]; skus?:string[]};
type Issue = {id:string; case_id:string; name:string; order_id:string|null; product:string|null; source:string;
  topic:string; branch:string|null; status:string; mentions:number; product_id?:string; sku?:string;
  branch_id?:string; reported_category?:string};
type Case = {id:string; channel:string; label:string; order_id:string|null; status:string; analysis_mode:string;
  analysis_state?:string; analysis_issue?:string};
type Coverage = {total:number; complete:number; failed:number; incomplete:number; unavailable:number;
  without_active_complaint:number};
type Summary = {sources:Bucket[]; branches:Bucket[]; products:Bucket[]; states:Bucket[]; repeats:Repeat[];
  issues:Record<string,Issue>; cases:Case[]; repeated_mentions:number; priority:string[]; coverage?:Coverage;
  quality_signals?:{case_id:string;id:string;order_id:string;topic:string;risk:string;complaint:boolean}[];
  without_active_complaint?:string[]};
type Quote = {turn:number; quote:string};
type Detail = Case & {turn_limits?:TurnLimit[]; exchange_context?:ExchangeContext[]; texts:string[]; receipt:string|null; analysis_version:string|null;
  business_execution?:{status_text:string; request_id:string; receipt_id?:string; reservation_id?:string}; issues:{
  id:string; name:string; kind:string; product:string|null; line_id:number|null; source:string; issue_status:string;
  sku?:string; reported_category?:string;
  topic:string; branch:string|null; turn:number; evidence:string[]; sentiment:string; experience:string;
  outcome_evidence:Quote|null; previous_mentions:Quote[]; event?:{personal_fit?:boolean;mentions:Quote[];risk:string;subject_span?:{quote:string};target_evidence?:Quote;
    concern_id?:string; read?:string; lookup?:string; target?:string; change_span?:Quote|null;
    history?:ReplyStep[]};
}[]};

const names:Record<string,string> = {
  open:'未解决', replied_unresolved:'已回复 · 未确认解决', resolved:'客户确认解决', withdrawn:'已撤回',
  corrected:'已纠正', historical:'历史 · 待核对', complaint:'投诉', praise:'好评', inquiry:'咨询',
  negative_experience:'负面体验', positive:'正向', negative:'负向', neutral:'中性', mixed:'混合', unknown:'未知',
  leak:'渗漏', power:'异常断电', comfort:'佩戴不适', damage:'损坏', wrong_variant:'发错款式',
  missing_part:'缺件', condition:'商品状况', delivery:'配送情况', counter_service:'柜台服务',
  instruction:'处理指引', delay:'处理延迟', payment:'款项', other:'其他',
  'product issue':'商品质量', 'store service issue':'门店服务', 'customer service response issue':'在线客服',
  'delivery/logistics issue':'物流与履约', 'refund/exchange process issue':'售后', 'billing/invoice issue':'账单',
  unclear:'来源待核查', registered:'已登记', handoff:'待人工接手', replied:'已回复',
  draft:'待审核', approved:'已审核', simulated_sent:'已模拟回传',
  non_complaint:'非投诉', complete:'已分析', failed:'分析失败', incomplete:'尚未分析最新消息', unavailable:'没有可用分析',
  product_quality:'商品质量', product_specification:'商品规格不符', order_fulfillment:'订单履约 · 发错商品',
  shipping:'物流与履约', store:'门店服务', support:'在线客服', after_sales:'售后', billing:'账单',
  product:'商品', unspecified:'来源待核查',
  catalog:'商品说明', ordered:'订单规格', review_material:'核查材料提示', return_terms:'退货条件',
  exchange_terms:'换货条件', inventory:'库存', procedure:'办理流程',
};
const label = (key:string) => names[key] || key;

async function request<T>(path=''):Promise<T> {
  const result = await fetch('/api/research/complaint-intelligence'+path, {cache:'no-store'});
  if (!result.ok) throw new Error('暂时无法读取投诉证据。');
  return result.json();
}

export function ComplaintIntelligence() {
  const [summary,setSummary] = useState<Summary>();
  const [selection,select] = useState<{key:string; label:string; ids:string[]}>();
  const [channel,setChannel] = useState('');
  const [query,setQuery] = useState('');
  const [filters,setFilters] = useState<Record<string,string>>({});
  const [detail,setDetail] = useState<Detail>();
  const [activeIssue,setIssue] = useState('');
  const [error,setError] = useState('');
  const [loading,setLoading] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  function load() {
    setError('');setLoading(true);
    void request<Summary>().then(data=>{setSummary(data);select(undefined);})
      .catch((e:Error)=>setError(e.message)).finally(()=>setLoading(false));
  }
  useEffect(load,[]);
  async function open(caseId:string, issueId:string, button:HTMLButtonElement) {
    opener.current=button;
    setError('');setLoading(true);
    try {
      const row=await request<Detail>('/'+encodeURIComponent(caseId));
      setDetail(row);setIssue(issueId);dialog.current?.showModal();
    } catch (e) {setError((e as Error).message);}
    finally {setLoading(false);}
  }
  const cases = new Map(summary?.cases.map(item=>[item.id,item]));
  const allIssues = Object.values(summary?.issues ?? {});
  const fields = [
    {key:'product_id',title:'商品家族',values:summary?.products.map(row=>[row.key,row.label]) ?? []},
    {key:'sku',title:'商品 SKU',values:[...new Set(allIssues.flatMap(row=>row.sku ? [row.sku] : []))].sort().map(sku=>[sku,sku])},
    {key:'branch_id',title:'被投诉门店',values:summary?.branches.map(row=>[row.key,row.label]) ?? []},
    {key:'reported_category',title:'报告来源',values:[...new Set(allIssues.flatMap(row=>row.reported_category ? [row.reported_category] : []))].sort().map(key=>[key,label(key)])},
    {key:'status',title:'处理状态',values:summary?.states.map(row=>[row.key,label(row.label)]) ?? []},
  ] as const;
  const needle = query.trim().toLowerCase();
  const issues = (selection?.ids ?? Object.keys(summary?.issues ?? {})).flatMap(id=>{
    const issue=summary?.issues[id];
    if (!issue) return [];
    const record=cases.get(issue.case_id);
    if (channel && channel!==record?.channel) return [];
    if (fields.some(field=>filters[field.key] && filters[field.key]!==issue[field.key])) return [];
    const terms=[issue.name,issue.order_id,issue.product,issue.sku,issue.branch,record?.label,label(issue.topic),label(issue.source)];
    if (needle && !terms.some(term=>term?.toLowerCase().includes(needle))) return [];
    return [issue];
  });
  function choose(key:string, title:string, ids:string[]) {
    select(selection?.key === key ? undefined : {key,label:title,ids});
  }
  function group(title:string, prefix:string, buckets:Bucket[]) {
    if (!buckets.length) return null;
    return <section>
      <div className="research-chart-head"><h2>{title}</h2></div>
      <div className="research-breakdown">{buckets.map(bucket=>
        <button className="m2-insight-count" key={bucket.key} aria-pressed={selection?.key===prefix+bucket.key}
          onClick={()=>choose(prefix+bucket.key,label(bucket.label),bucket.ids)}>
          <b>{label(bucket.label)}</b><span>{bucket.count} 项</span>
        </button>)}</div>
    </section>;
  }
  return <>
    <div className="research-chart-head"><h2>投诉与管理洞察</h2>
      <button onClick={load} disabled={loading}>刷新统计</button></div>
    <div className="research-filter">
      <label>渠道<select value={channel} onChange={e=>setChannel(e.target.value)}>
        <option value="">全部</option><option value="email">邮件</option><option value="chat">聊天</option>
      </select></label>
      <label>搜索事项<input value={query} onChange={e=>setQuery(e.target.value)} placeholder="订单、商品、问题或门店"/></label>
      {summary?.coverage&&fields.map(field=><label key={field.key}>{field.title}
        <select aria-label={field.title} value={filters[field.key]||''} onChange={e=>setFilters({...filters,[field.key]:e.target.value})}>
          <option value="">全部</option>
          {field.values.map(([value,title])=><option value={value} key={value}>{title}</option>)}
        </select>
      </label>)}
      <button onClick={()=>{select(undefined);setChannel('');setQuery('');setFilters({});}}>清空筛选</button>
    </div>
    {error&&<p role="alert">{error}</p>}
    {!summary&&loading&&<p role="status">正在读取投诉事项…</p>}
    {summary&&<>
      <div className="research-context">
        <b>证据覆盖</b>
        {summary.coverage ? <>
          <span>已分析 {summary.coverage.complete}/{summary.coverage.total} 条记录 · {summary.coverage.without_active_complaint} 条已分析记录无当前投诉</span>
          <small>分析失败 {summary.coverage.failed} · 尚未完成 {summary.coverage.incomplete} · 无可用分析 {summary.coverage.unavailable}。统计仅覆盖已完成的分析。</small>
          {summary.coverage.total>summary.coverage.complete&&<details><summary>查看分析缺失记录</summary>
            <div className="research-member-list">{summary.cases.filter(row=>row.analysis_state!=='complete').map(row=>
              <button key={row.id} onClick={e=>open(row.id,'',e.currentTarget)}>{row.order_id} · {row.label} · {label(row.analysis_state||'unavailable')}</button>)}</div>
          </details>}
          {!!summary.without_active_complaint?.length&&<details><summary>查看无当前投诉的记录</summary>
            <div className="research-member-list">{summary.without_active_complaint.map(id=>{
              const row=cases.get(id);
              return row&&<button key={id} onClick={e=>open(id,'',e.currentTarget)}>{row.order_id} · {row.label}</button>;
            })}</div>
          </details>}
        </> : <span>{summary.cases.length} 个会话对象 · {Object.keys(summary.issues).length} 项投诉</span>}
        <small>已关联 {summary.repeated_mentions} 条跨轮证据。重复商品问题按商品家族和独立订单计，是排查线索。</small>
      </div>
      <section>
        <div className="research-chart-head"><h2>跨订单重复商品问题</h2>
          {!!summary.priority?.length&&<button aria-pressed={selection?.key==='priority'}
            onClick={()=>choose('priority','重复且未解决',summary.priority)}>重复且未解决 {summary.priority.length} 项</button>}
        </div>
        {!summary.repeats.length&&<p>当前没有符合聚合条件的重复商品问题。</p>}
        <div className="research-breakdown">{summary.repeats.map(repeat=>{
          const key=repeat.product_id+'/'+repeat.topic;
          const title=repeat.product+' · '+label(repeat.topic);
          return <button className="m2-insight-count" key={key} aria-pressed={selection?.key===key}
            onClick={()=>choose(key,title,repeat.ids)}><b>{title}</b><span>{repeat.orders} 笔订单</span>
            {repeat.skus&&<small>{repeat.count} 项 · {repeat.skus.length} 个 SKU</small>}</button>;
        })}</div>
      </section>
      {!!summary.quality_signals?.length&&<details><summary>商品质量线索 · {summary.quality_signals.length} 项（含未表达投诉的报告）</summary>
        <div className="research-member-list">{summary.quality_signals.map(item=>
          <button key={item.id} onClick={e=>open(item.case_id,item.id,e.currentTarget)}>
            {item.order_id} · {label(item.topic)} · {item.complaint?'投诉':'仅报告'}{item.risk==='safety'?' · 安全待核查':''}
          </button>)}</div></details>}
      {group('当前投诉来源','source-',summary.sources)}
      {group('被投诉门店','branch-',summary.branches)}
      {group('关联商品','product-',summary.products)}
      {group('事项处理状态','status-',summary.states)}
      <div className="research-chart-head"><h2>投诉事项 <small>{issues.length} 项</small></h2>
        {selection&&<button onClick={()=>select(undefined)}>移除 {selection.label} 筛选</button>}</div>
      <div className="research-member-list">{issues.map(issue=><button key={issue.id} disabled={loading}
        onClick={e=>open(issue.case_id,issue.id,e.currentTarget)}><code>{issue.order_id||'订单待核实'}</code>
        <b>{issue.name}</b><span>{label(issue.reported_category||issue.source)} · {label(issue.status)}</span><span>原话与证据 →</span></button>)}</div>
      {!issues.length&&<p>没有符合当前条件的投诉事项。</p>}
    </>}
    <dialog className="research-detail m2-insight-dialog" ref={dialog} aria-label="投诉事项与原话"
      onClose={()=>opener.current?.focus()}>
      {detail&&<><header><div><small>{detail.channel==='email'?'客户邮件':'客户聊天'} · {detail.order_id||'订单待核实'}</small>
        <h2>{detail.label}</h2></div><button onClick={()=>dialog.current?.close()}>关闭 · 返回投诉统计</button></header>
        {detail.analysis_state&&detail.analysis_state!=='complete'&&<p>{label(detail.analysis_state)}。该记录尚未纳入投诉统计。</p>}
        <TurnLimits items={detail.turn_limits} exchange={detail.exchange_context}/>
        {[...detail.issues].sort((a,b)=>Number(b.id===activeIssue)-Number(a.id===activeIssue)).map(issue=>
          <article className="research-issue" key={issue.id}>
            <b>{issue.name} · {personalFit(issue.event)?'个人穿着感受':label(issue.kind)} · {label(issue.issue_status)}</b>
            <p>报告来源 {label(issue.reported_category||issue.source)} · 责任待核查 · 表达 {label(issue.sentiment)} · 体验 {label(issue.experience)}</p>
            <p>业务对象 {[issue.product,issue.sku,issue.branch].filter(Boolean).join(' · ') || '待核实'}</p>
            {issue.event?.concern_id&&<p>咨询依据 {label(issue.event.read||'unknown')} · {readStatus(issue.event.lookup||'unknown')}
              <small>　查询状态不代表已经解决</small></p>}
            {issue.event?.history?.map(step=><details key={step.turn+'-'+step.reply_sha}>
              <summary>第 {step.turn} 轮 · {step.draft?'待审原稿':'客户可见回复'} · {step.spans.length?'查看对应答复':'未定位到答复'}</summary>
              <LinkedReadings step={step} event={issue.event} fallback={issue.evidence}/>
              {step.spans.map((s,i)=><blockquote key={i}>{s.text}</blockquote>)}
              <small>原始版本指纹 {step.reply_sha.slice(0,12)} · 已答复不代表已解决</small>
            </details>)}
            {issue.event?.subject_span&&<blockquote><small>邮件标题 · </small>{issue.event.subject_span.quote}</blockquote>}
            {issue.event?.target_evidence&&<blockquote><small>规格来源 · 第 {issue.event.target_evidence.turn} 轮 · </small>{issue.event.target_evidence.quote}</blockquote>}
            {issue.evidence.map(text=><blockquote key={text}><small>{detail.channel==='email'?'邮件正文':'第 '+issue.turn+' 轮'} · </small>{text}</blockquote>)}
            {issue.outcome_evidence&&<blockquote><small>客户状态确认 · 第 {issue.outcome_evidence.turn} 轮 · </small>
              {issue.outcome_evidence.quote}</blockquote>}
            {issue.event?.mentions.slice(1).filter(m=>m.turn===issue.turn &&
              !issue.event?.history?.some(h=>h.turn===m.turn)).map((m,i)=>
              <blockquote key={i}><small>同轮补充 · </small>{m.quote}</blockquote>)}
            {!!issue.previous_mentions.length&&<details><summary>查看跨轮证据</summary>
              {issue.previous_mentions.map(item=><blockquote key={item.turn+item.quote}><small>第 {item.turn} 轮 · </small>
                {item.quote}</blockquote>)}</details>}
          </article>)}
        <details><summary>查看完整客户原话</summary>
          {detail.texts.map((text,i)=><p className="research-original" key={i}>{text}</p>)}</details>
        {detail.receipt&&<p>已回传回复 · 回执 <code>{detail.receipt}</code></p>}
        {detail.business_execution&&<p>本地业务 · {detail.business_execution.status_text} ·{' '}
          <code>{detail.business_execution.reservation_id||detail.business_execution.receipt_id||detail.business_execution.request_id}</code></p>}
        {detail.analysis_version&&<details><summary>查看分析版本</summary><code>{detail.analysis_version}</code></details>}
      </>}
    </dialog>
  </>;
}
