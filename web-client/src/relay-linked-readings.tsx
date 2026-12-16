import React from 'react';
import {personalFit, detailStatus, readingTitle, readStatus, scopeLabel, turnEvidence, type ReadingEvent, type ReplyStep} from './relay-reading-scope';

export {readingTitle,readStatus,type ReplyStep};

export type TurnLimit = {turn:number;source?:string;quote?:string;unverified?:boolean};
const decisions={stock:'库存查询',entry:'可申请换码核查',unavailable:'无可用换码入口'};
export type ExchangeContext={turn:number;quote:string;reads:{line:number;kind:keyof typeof decisions;target:string;sha:string}[]};
export function TurnLimits({items,exchange}:{items?:TurnLimit[];exchange?:ExchangeContext[]}) {
  if (!items?.length && !exchange?.length) return null;
  return <>{!!items?.length && <article className="b5-evidence relay-turn-limits">
    <b>客户限制与条件</b>
    {items.map((item,i)=><p className="relay-step-limit" key={i}>
      <small>{item.source==='subject'?'邮件标题':'第 '+item.turn+' 轮'} · </small>
      {item.unverified?'原话位置待核实':item.quote}
    </p>)}
    <small>按当时原话记录，操作授权以业务回执为准。</small>
  </article>}
  {!!exchange?.length && <article className="b5-evidence relay-exchange-context">
    <b>换码咨询与入口依据</b>
    {exchange.map(row=><div className="relay-option-source" key={row.turn}>
      <p><small>第 {row.turn} 轮 · </small>{row.quote}</p>
      {row.reads.map((read,i)=><p key={i}><small>订单行 {read.line} · {read.target} · {decisions[read.kind]} · 版本 {read.sha.slice(0,10)}</small></p>)}
    </div>)}
    <small>咨询和查看入口均不授权预留。是否已办理请查业务回执。</small>
  </article>}</>;
}

export function LinkedReadings({step,event,fallback}:{step:ReplyStep;event?:ReadingEvent;fallback?:string[]}) {
  const quotes=turnEvidence(event,step.turn);
  const detail=detailStatus(step);
  return <>
    {quotes.map((quote,i)=><p className="relay-step-source" key={i}><small>本轮原话 · </small>{quote}</p>)}
    {!quotes.length && !!fallback?.length && <p><small>原始诉求 · </small>{fallback.join(' / ')}</p>}
    <small className="relay-step-scope">
      {[personalFit(event)&&'个人穿着感受',step.target && '目标 '+step.target,readStatus(step.read),detail].filter(Boolean).join(' · ')}
    </small>
    {step.records?.map(row=><div className="relay-bound-reading" key={row.index}>
      <small>{[row.order_id,scopeLabel(row),row.sku,row.ordered_variant || row.variant,
          row.source,row.as_of].filter(Boolean).join(' · ')}</small>
      <p>{row.text}</p>
      <small>依据 {row.index+1} · 版本 {row.sha.slice(0,10)}</small>
    </div>)}
    {(step.records?.length||0)<step.fields.length&&<small>本版本缺少可核实的字段快照</small>}
  </>;
}
