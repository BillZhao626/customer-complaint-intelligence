import React, {useEffect, useRef, useState} from 'react';
import {ComplaintIntelligence} from './relay-complaint-intelligence';

type Member = {channel?:string; id:string; label:string; message_count:number; kind:string; status:string; analysis_mode:string};
type Summary = {grounded?:boolean; complaint_management?:boolean; events:number; counts:Record<string,number>; states:Record<string,number>;
  complaint_sources:Record<string,number>; source_members?:Record<string,string[]>; service_results:Record<string,number>; analyzed:number; offline:number; reviewed:number; mirrors:number; members:Member[]};
type Detail = Member & {texts:string[]; sentiment:string; analysis_version:string|null; linked_case:string|null;
  ticket:string|null; verification:string|null; receipt:string|null; resolved:boolean; service_result:string|null;
  issues:{state?:string; turn?:number; name:string; kind:string; source:string; sentiment:string; responsibility:string; evidence:string[]; experience:string; requests:string[]}[]};
const words:Record<string,string> = {
  complaint:'投诉', inquiry:'咨询', praise:'好评', negative_experience:'负面体验', other:'其他', unknown:'待明确', open:'会话进行中',
  registered:'已登记', handoff:'等待接手', taken_over:'已接手', verified:'已核对',
  replied:'已回复', simulated_sent:'已模拟回传', draft:'待审核', current:'当前', historical:'历史', resolved:'已解决', corrected:'已纠正', withdrawn:'已撤回', offline:'离线判据', model:'模型分析',
  positive:'正向', negative:'负向', neutral:'中性', mixed:'混合',
  'refund/exchange process issue':'退换售后', 'delivery/logistics issue':'物流配送',
  'store service issue':'门店服务', 'product issue':'商品问题', unclear:'待核实',
  'customer service response issue':'客服响应', 'billing/invoice issue':'费用与发票', none:'未涉及',
  answered:'已回答所查事项', partly_answered:'部分信息待核实', bind:'待选订单', confirm:'待客户确认',
  evidence:'待客户补充', human:'可转人工', general:'已回应',
};
export const chatLabel=(key:string)=>words[key]||"待明确";
const label=chatLabel;

async function get<T>(path=''):Promise<T> {
  const response=await fetch('/api/research/chat-insights'+path,{cache:'no-store'});
  if(!response.ok) throw new Error('聊天证据暂时无法读取。');
  return response.json();
}

export function ChatInsights() {
  const [data,setData]=useState<Summary>();
  const [detail,setDetail]=useState<Detail>();
  const [kind,setKind]=useState('');
  const [status,setStatus]=useState('');
  const [selectedSource,setSource]=useState('');
  const [error,setError]=useState('');
  const [detailLoading,setDetailLoading]=useState(false);
  const dialog=useRef<HTMLDialogElement>(null);
  const opener=useRef<HTMLButtonElement|null>(null);
  function load(){setError('');void get<Summary>().then(setData).catch((e:Error)=>setError(e.message));}
  useEffect(load,[]);
  async function open(id:string, button:HTMLButtonElement) {
    opener.current=button;
    setError('');setDetailLoading(true);
    try{setDetail(await get<Detail>('/'+encodeURIComponent(id)));dialog.current?.showModal();}
    catch(e){setError((e as Error).message);}
    finally{setDetailLoading(false);}
  }
  const [sourceMembers,setSourceMembers]=useState<string[]>([]);
  const members=data?.members.filter(row=>(!kind||row.kind===kind)&&(!status||row.status===status)
    &&(!selectedSource||sourceMembers.includes(row.id)))??[];
  function filterSource(value:string) {
    setSource(selectedSource===value?'':value);
    setSourceMembers(data?.source_members?.[value]??[]);
  }
  if (data?.complaint_management) return <ComplaintIntelligence/>;
  return <>
    <div className="research-filter">
      <label>反馈类型<select value={kind} onChange={e=>setKind(e.target.value)}>
        <option value="">全部</option>{Object.keys(data?.counts??{}).map(k=><option key={k} value={k}>{label(k)}</option>)}
      </select></label>
      <label>会话状态<select value={status} onChange={e=>setStatus(e.target.value)}>
        <option value="">全部</option>{Object.keys(data?.states??{}).map(k=><option key={k} value={k}>{label(k)}</option>)}
      </select></label><button onClick={load}>刷新统计</button>
    </div>
    {error&&<p role="alert">{error}</p>}
    {!data&&!error&&<p role="status">正在读取保存的聊天记录…</p>}
    {data&&<>
      <div className="research-context"><b>{data.grounded?'邮件与聊天事项':'聊天渠道'}</b><span>{data.events} 个会话对象</span>
        <small>同一会话和商品按一个事件计。同案工作台记录 {data.mirrors} 条，沿用同一个事件编号。</small></div>
      <div className="research-kpis">
        {['complaint','inquiry','praise'].map(key=><button key={key} onClick={()=>setKind(kind===key?'':key)}>
          <small>{label(key)}会话</small><strong>{data.counts[key]||0} / {data.events}</strong>
        </button>)}
      </div>
      <div className="research-context"><span>有效分析 {data.analyzed} · 待明确分析 {data.events-data.analyzed}</span>
        <span>离线判据 {data.offline} · 有回传回执 {data.reviewed}</span></div>
      <div className="research-chart-head"><h2>投诉事项来源</h2></div>
      <div className="research-breakdown">{Object.entries(data.complaint_sources).map(([source,n])=>
        data.grounded
          ? <button className="m2-insight-count" key={source} aria-pressed={source===selectedSource} onClick={()=>filterSource(source)}><b>{label(source)}</b><span>{n} 项</span></button>
          : <div className="m2-insight-count" key={source}><b>{label(source)}</b><span>{n} 项</span></div>)}</div>
      {!Object.keys(data.complaint_sources).length&&<p>暂无带原文证据的投诉事项。</p>}
      <div className="research-chart-head"><h2>会话成员 <small>{members.length} / {data.events}</small></h2>
        <button onClick={()=>{setKind('');setStatus('');setSource('');}}>清空筛选</button></div>
      <div className="research-member-list">{members.map(row=><button key={row.id} disabled={detailLoading}
        onClick={e=>open(row.id,e.currentTarget)}><code>{row.id.slice(0,8)}</code><b>{data.grounded&&row.channel==='email'?'邮件 · ':''}{row.label}</b>
        <span>{label(row.kind)} · {label(row.status)} · {row.message_count} 条</span><span>原话与证据 →</span></button>)}</div>
      {!members.length&&<p>当前条件下没有已保存的会话。</p>}
    </>}
    <dialog className="research-detail m2-insight-dialog" ref={dialog} aria-label="聊天原话与证据"
      onClose={()=>opener.current?.focus()}>
      {detail&&<><header><div><small>{detail.channel==='email'?'客户邮件':'客户聊天'}</small><h2>{detail.label}</h2></div>
        <button onClick={()=>dialog.current?.close()}>关闭 · 返回统计</button></header>
        <p>{label(detail.kind)} · {label(detail.status)} · {label(detail.analysis_mode)}</p>
        {detail.status === "open" && detail.service_result && <p>助手回应结果 · {label(detail.service_result)}</p>}
        <h3>客户原话</h3>{detail.texts.map((text,i)=><p key={i} className="research-original">{text}</p>)}
        <h3>分析与原文证据</h3><p>表达情绪：{label(detail.sentiment)}</p>
        {detail.issues.map((issue,i)=><article className="research-issue" key={i}>
          <b>{issue.name} · {label(issue.kind)}{issue.state&&` · ${label(issue.state)}`}</b>
          <p>报告来源：{label(issue.source)} · 责任：{issue.responsibility} · 表达情绪：{label(issue.sentiment)}{issue.experience && ` · 体验：${label(issue.experience)}`}</p>
          {!!issue.requests?.length && <p>诉求：{issue.requests.join("；")}</p>}
          {issue.evidence.map(quote=><blockquote key={quote}>{issue.turn&&<small>{detail.channel==="email"?"邮件正文":`第 ${issue.turn} 轮`} · </small>}{quote}</blockquote>)}
        </article>)}
        {!detail.issues.length&&<p>此会话目前没有可关联的事项证据。</p>}
        {detail.verification&&<><h3>本地核查</h3><p>{detail.verification}</p></>}
        {detail.receipt&&<p>已回传回复 · 回执 <code>{detail.receipt}</code></p>}
        <p>处理结果：{detail.resolved?'已解决':'未确认解决'}</p>
        {detail.analysis_version&&<details><summary>分析版本</summary><code>{detail.analysis_version}</code></details>}
        {detail.ticket&&<a href={'/staff/?view=chat&ticket='+encodeURIComponent(detail.ticket)}>在客服收件箱打开同案 ↗</a>}
      </>}
    </dialog>
  </>;
}
