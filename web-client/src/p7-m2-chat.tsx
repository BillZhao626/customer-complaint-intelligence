import {chatLabel} from "./p7-m2-chat-insights";
import React, {FormEvent, useEffect, useLayoutEffect, useRef, useState} from 'react';
import {Insights} from './research';
import {Icon, Tag} from './p5b5';
import {ChatInsights} from './p7-m2-chat-insights';
import './p7-m2-chat.css';

type Intent = {goal: string; size: string; condition: string; edited?: boolean; service_kind?: string; line_id?: number|null; reservation_offer?: string};
type Order = {id: string; label: string};
type State = {localized_controls?:boolean; revision: number; object: string | null; orders: Order[]; busy: boolean;
  route: string | null; intent: Intent | null; material: {status: string} | null; status: string | null; live: boolean};
type Fact = {text_en?:string; ordered_variant?:string; key: string; text: string; value: string; source: string; as_of: string | null; order: string | null; in_reply?: boolean};
type BusinessRequest = {
  status: 'received'|'under_review'|'completed'; service_kind?:string; requested_variant?:string; reservation_id?:string;
  request_id: string; order_id: string; status_text: string; receipt_id: string; can_reserve?: boolean;
};
type Timeline = Partial<State> & {seq: number; time: string; kind: string; text?: string;
  author?: string; source?: string; label?: string; stage?: string; material_label?: string; operation?: string; fact?: Fact; receipt?: string; business?: BusinessRequest};
type Snapshot = {session: string; events: Timeline[]; cursor: number; state: State};
type Role = 'staff' | 'management';
const STATUS: Record<string, string> = {confirmed: '诉求已确认', registered: '已登记本地核查', handoff_pending:'正在登记',
  handoff: '等待接手', taken_over: '客服已接手', verified: '本地记录已核对', replied: '已收到回复', withdrawn:'已撤回待确认诉求'};
const TIME = new Intl.DateTimeFormat('zh-CN', {hour: '2-digit', minute: '2-digit'});

class RequestError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}
async function request<T>(path: string, payload?: Record<string, unknown> | File): Promise<T> {
  const headers = payload ? {'Content-Type': payload instanceof File ? payload.type : 'application/json'} : undefined;
  const res = await fetch(path, {method: payload ? 'POST' : 'GET', headers, cache: 'no-store',
    body: payload instanceof File ? payload : payload ? JSON.stringify(payload) : undefined});
  const result = await res.json();
  if (!res.ok) throw new RequestError(res.status,
    typeof (result.message ?? result.detail) === 'string' ? result.message ?? result.detail : '操作未完成，请刷新后重试。');
  return result as T;
}
const messageOf = (error: unknown) => error instanceof Error ? error.message : '暂时无法连接，请重试。';

function Wordmark({english=false}:{english?:boolean}) {
  return <div className="m2-brand"><span className="m2-mark" aria-hidden="true">r<span>·</span></span><div>
    <b>{english?'Relay':'Relay 服务'}</b><small>{english?'Customer support':'客户支持'}</small>
  </div></div>;
}

const factLabels: Record<string,string> = {
  inventory: '库存', delivery: '配送', refund: '退款', product: '商品资料', order: '订单', policy: '售后政策', eligibility: '售后资格',
  billing: '账单核对范围',
};

const enFacts:Record<string,string>={
  inventory:'Stock', delivery:'Delivery', refund:'Refund', product:'Product details', order:'Order',
  policy:'Service policy', eligibility:'Eligibility', billing:'Payment records available here'
};
const enStatus:Record<string,string>={
  confirmed:'Request confirmed', registered:'Review registered', handoff_pending:'Registering your request',
  handoff:'Waiting for staff', taken_over:'Staff are reviewing your request', verified:'Local records checked',
  replied:'Reply received', withdrawn:'Pending request withdrawn'
};

function RequestReceipt({initial,revision,en}: {initial: BusinessRequest;revision: number;en: boolean}) {
  const [row,setRow] = useState(initial);
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  const generation=useRef(0);
  const refresh=React.useCallback(async () => {
    const current=++generation.current;
    setBusy(true);
    setError('');
    try {
      const next=await request<BusinessRequest>('/api/customer/requests/'+encodeURIComponent(initial.request_id));
      if (current!==generation.current) return;
      if (next.order_id!==initial.order_id || next.request_id!==initial.request_id ||
          next.receipt_id!==initial.receipt_id) {
        throw new Error(en?'Could not verify this receipt.':'无法核对这笔申请的回执。');
      }
      setRow(next);
    } catch (failure) {
      if (current===generation.current) setError(messageOf(failure));
    } finally {
      if (current===generation.current) setBusy(false);
    }
  },[initial.order_id,initial.request_id,initial.receipt_id,en]);
  // Timeline events are append-only. Read the current request on reload and on staff updates.
  useEffect(()=>{
    void refresh();
    return ()=>{ ++generation.current; };
  },[refresh,revision]);
  const reserved=row.status==='completed' && row.reservation_id && row.service_kind==='exchange';
  const currentText=reserved ?
    (en?'Size '+row.requested_variant+' reserved. Reservation receipt '+row.reservation_id+'.':
      '已预留 '+row.requested_variant+'，预留回执 '+row.reservation_id+'。') :
    en ? ({received:'Registered, awaiting staff review.',under_review:'Staff are reviewing this request.',
      completed:'Review completed.'}[row.status] || row.status_text) : row.status_text;
  return <section className="m2-card" aria-label={en?'Review request':'核查申请'}>
    <h3>{en?'Review request':'核查申请'}</h3>
    <p role="status">{error ? (en?'Current status unavailable.':'暂时无法读取当前状态。') :
      busy ? (en?'Checking progress…':'正在核对进度…') : currentText}</p>
    <p><small>{en?'Request':'申请'} {row.request_id} · {en?'Receipt':'回执'} {row.receipt_id}</small></p>
    <button type="button" disabled={busy} onClick={()=>void refresh()}>{en?'Check progress':'查看核查进度'}</button>
    {error&&<p role="alert">{error}</p>}
  </section>;
}

function OrderChooser({state, choose, disabled, english=false}: {english?:boolean; state: State; choose: (id: string)=>void; disabled: boolean}) {
  return <div className="m2-order-grid">{state.orders.map(order =>
    <button type="button" key={order.id} disabled={disabled || state.object === order.id} onClick={()=>choose(order.id)}>
      <strong>{order.label}</strong><small>{order.id}{state.object === order.id && (english?' · Current order':' · 当前订单')}</small>
    </button>)}</div>;
}

const goalEn: Record<string,string> = {
  '核对换货资格':'Check exchange eligibility', '核对售后资格':'Check service eligibility',
  '仅核对库存':'Check stock only', '核对退货资格':'Check return eligibility',
  '核查投诉':'Review a complaint', '核查缺件':'Check missing items', '核对物流异常':'Check a delivery issue',
  '核查退货运费':'Check return postage', '核查退款进度':'Check refund status'
};
function IntentCard({value, disabled, edit, confirm, withdraw, en}: {en:boolean; value: Intent; disabled: boolean;
  edit: (intent: Intent)=>Promise<boolean>; confirm: (hold: boolean)=>void; withdraw: ()=>void}) {
  const [form, setForm] = useState<Intent | null>(null);
  const [hold, setHold] = useState(false);
  const t=(zh:string,english:string)=>en?english:zh;
  const canHold = value.service_kind === 'exchange' && !!value.reservation_offer && value.size === value.reservation_offer;
  const choices = value.service_kind && value.line_id == null ? [value.goal] :
    [...new Set([value.goal, '核对换货资格', '核对售后资格', '仅核对库存'])];
  return <section className="m2-card" aria-label={t('核对诉求','Review request')}>
    <h3>{t('核对这次想先查什么','Review your request')}</h3>
    {form ? <form className="m2-intent-edit" onSubmit={async e=>{
      e.preventDefault();
      if (await edit(form)) setForm(null);
    }}>
      <label>{t('事项','Request')}<select value={form.goal} onChange={e=>setForm({...form,goal:e.target.value})}>
        {choices.map(goal=><option key={goal}>{en ? goalEn[goal] || goal : goal}</option>)}
      </select></label>
      <label>{t('尺码或偏好','Size or preference')}<input value={form.size} maxLength={24} onChange={e=>setForm({...form,size:e.target.value})}/></label>
      <label>{t('办理条件','Conditions')}<textarea value={form.condition} maxLength={480}
        onChange={e=>setForm({...form,condition:e.target.value})}/></label>
      <div className="m2-actions"><button type="button" onClick={()=>setForm(null)}>{t('取消','Cancel')}</button>
        <button className="m2-primary" disabled={disabled}>{t('保存修改','Save changes')}</button></div>
    </form> : <>
      <dl className="m2-fields"><div><dt>{t('事项','Request')}</dt><dd>{en ? goalEn[value.goal] || value.goal : value.goal}</dd></div>{value.size &&
        <div><dt>{t('偏好','Preference')}</dt><dd>{value.size}</dd></div>}{value.condition&&<div><dt>{t('条件','Conditions')}</dt><dd>{value.condition==='核实后再决定是否办理' ? t(value.condition,'Decide after verification') : value.condition}</dd></div>}</dl>
      <small>{t('确认后将这项核查登记到本地客服工作台。','Confirm to register this review with local support.')}</small>
      {canHold && <p><label><input type="checkbox" checked={hold} disabled={disabled}
        onChange={event=>setHold(event.target.checked)}/> {en ? 'Allow staff to reserve one item in '+value.size+' after checking its condition' : '同意客服核实品相后预留 '+value.size+' 1 件'}</label></p>}
      <div className="m2-actions"><button type="button" onClick={withdraw} disabled={disabled}>{t('撤回待确认诉求','Withdraw pending request')}</button>
        <button type="button" onClick={()=>setForm({...value})} disabled={disabled}>{t('修改诉求','Edit request')}</button>
        <button className="m2-primary" type="button" onClick={()=>confirm(canHold && hold)} disabled={disabled}>{t('确认并登记核查','Confirm review')}</button>
      </div>
    </>}
  </section>;
}

export function CustomerChat() {
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [text, setText] = useState('');
  const [error, setError] = useState('');
  const [working, setWorking] = useState(false);
  const [orderOpen, setOrderOpen] = useState(false);
  const [connected, setConnected] = useState(true);
  const [atEnd, setAtEnd] = useState(true);
  const orderTrigger = useRef<HTMLButtonElement>(null);
  const stream = useRef<EventSource | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const history = useRef<HTMLDivElement>(null);
  const upload = useRef<HTMLInputElement>(null);
  const stick = useRef(true);

  function listen(result: Snapshot) {
    stream.current?.close();
    setSnapshot(result);
    const es = new EventSource('/api/customer/events?after=' + result.cursor);
    stream.current = es;
    es.onopen = ()=>setConnected(true);
    es.onerror = ()=>setConnected(false);
    es.onmessage = (message)=>{
      const event = JSON.parse(message.data) as Timeline;
      setSnapshot(previous=>{
        if (!previous || previous.cursor >= event.seq) return previous;
        const state = event.kind === 'state' ? {...previous.state, ...event} : previous.state;
        return {...previous,state,events:[...previous.events,event],cursor:event.seq};
      });
    };
  }

  useEffect(()=>{
    let active = true;
    request<Snapshot>('/api/customer/session',{}).then(data=>{if(active) listen(data);})
      .catch(reason=>{if(active) setError(messageOf(reason));});
    return ()=>{active=false; stream.current?.close();};
  },[]);
  useLayoutEffect(()=>{
    if (stick.current && history.current) {
      history.current.scrollTop = history.current.scrollHeight;
      setAtEnd(true);
    }
  },[snapshot?.cursor, working]);
  const state = snapshot?.state;
  const order = state?.orders.find(item=>item.id === state.object);

  async function refresh() {
    listen(await request<Snapshot>('/api/customer/session'));
  }
  async function perform(action: string, payload: Record<string, unknown> = {}, photo?: File) {
    if (!state || working) return false;
    setWorking(true);
    setError('');
    try {
      const operation = crypto.randomUUID();
      if (photo) await request('/api/customer/material?' + new URLSearchParams({operation,revision:String(state.revision)}), photo);
      else await request('/api/customer/operations', {operation,revision:state.revision,action,...payload});
      if (action === 'message' || action === 'bind') {
        stick.current = true;
        setAtEnd(true);
      }
      // The accepted operation is durable even if the follow-up read temporarily fails.
      await refresh().catch(()=>setConnected(false));
      return true;
    } catch (reason) {
      setError(messageOf(reason));
      if (reason instanceof RequestError && reason.status === 409) await refresh().catch(()=>undefined);
      return false;
    } finally {
      setWorking(false);
    }
  }
  async function choose(id: string) {
    if (await perform('bind',{object:id})) {
      setOrderOpen(false);
      orderTrigger.current?.focus();
    }
  }
  async function send(e: FormEvent) {
    e.preventDefault();
    if (text.trim() && await perform('message',{text:text.trim()})) setText('');
    input.current?.focus();
  }
  async function newChat() {
    setWorking(true);
    setError('');
    try { listen(await request<Snapshot>('/api/customer/session?new=true',{})); setOrderOpen(false); setText(''); }
    catch (reason) { setError(messageOf(reason)); }
    finally { setWorking(false); }
  }

  const events = snapshot?.events ?? [];
  const repliedOrders = new Set(events.filter(event => event.kind === 'message' && event.receipt).map(event => event.object));
  const visible = events.filter(event => event.kind !== 'state' && event.kind !== 'progress' && event.kind !== 'customer_action' &&
    (event.kind !== 'service_fact' || (event.object || null) === state?.object) &&
    !(event.kind === 'result' && repliedOrders.has(event.object) &&
      (event.status === 'verified' || event.status === 'replied')));
  const progress = state?.busy ? [...events].reverse().find(event=>event.kind === 'progress') : undefined;
  const offer = [...visible].reverse().find(event=>event.kind === 'offer' && (event.object || null) === state?.object && event.route === state?.route);
  const latestCustomer=[...events].reverse().find(event=>event.kind==='message' &&
    event.author==='customer' && event.object===state?.object)?.text || '';
  const en=!!latestCustomer && /[a-z]/i.test(latestCustomer) && !/[\u3400-\u9fff]/.test(latestCustomer);
  const t=(zh:string,english:string)=>en?english:zh;
  const disabled = working || !!state?.busy;
  const english = !!state?.localized_controls && en;
  const ui=(zh:string,englishText:string)=>english?englishText:zh;
  const visibleStatus = state?.status && (english?enStatus:STATUS)[state.status];
  const source=(v:string)=>english&&v==='Relay Store 业务记录'?'Relay Store record':v;
  const hasStatusInThread = (state?.status === 'replied' && repliedOrders.has(state.object)) || visible.some(event =>
    event.kind === 'result' && event.status === state?.status && (event.object || null) === state?.object);
  function controls() {
    if (!state || state.busy) return null;
    if (state.route === 'bind') return <section className="m2-card"><h3>{ui('选择要咨询的订单','Choose an order')}</h3><OrderChooser english={english} state={state} choose={choose} disabled={disabled}/></section>;
    if (state.route === 'evidence') return <section className="m2-card" aria-label={t('补充凭证','Add evidence')}>
      <h3>{t('可以补充一张相关照片','Add an existing photo')}</h3><p> {en ? 'An existing photo of the issue, PNG or JPEG up to 5 MB.' : (offer?.material_label ?? '能看到商品问题的照片')+'。支持 5 MB 以内的 PNG 或 JPEG。'}</p>
      <input ref={upload} type="file" accept="image/png,image/jpeg" aria-label={t('选择照片','Choose photo')} hidden
        onChange={event=>{const f=event.currentTarget.files?.[0]; if(f) void perform('upload',{},f); event.currentTarget.value='';}}/>
      <div className="m2-actions"><button onClick={()=>perform('unavailable')} disabled={disabled}>{t('无法提供','No photo available')}</button>
        <button className="m2-primary" onClick={()=>upload.current?.click()} disabled={disabled}>{t('上传照片','Upload photo')}</button></div>
    </section>;
    if (state.route === 'confirm' && state.intent) return <IntentCard en={en} key={JSON.stringify([state.object,state.intent])}
      value={state.intent} disabled={disabled} edit={({goal,size,condition})=>perform('edit',{goal,size,condition})}
      confirm={hold=>void perform('confirm',hold ? {exchange_hold:true} : {})} withdraw={()=>void perform('withdraw')}/>;
    if (state.route === 'human') return <section className="m2-card"><h3>{t('转本地人工','Local support')}</h3>
      <button className="m2-primary" disabled={working} onClick={()=>perform('human')}>{t('请求人工接手','Request staff assistance')}</button></section>;
    return null;
  }
  return <div className="m2 m2-shell" lang={english?'en':undefined}>
    <aside className="m2-rail"><Wordmark english={english}/><button className="m2-new" type="button" disabled={disabled} onClick={newChat}>＋ {ui('新会话','New chat')}</button>
      <div className="m2-current"><span>{ui('当前会话','Current chat')}</span><b>{ui('订单咨询与售后','Order support')}</b></div>
      <div className="m2-rail-bottom"><span className="m2-dot"/>{state?.live ? ui('真实模型 · 本地业务','Live model, local demo') : ui('离线演示','Offline demo')}
        <nav aria-label={ui('工作台入口','Workspaces')}><a href="/staff/">{ui('客服工作台','Staff')}</a><a href="/management/">{ui('管理洞察','Insights')}</a></nav>
      </div>
    </aside>
    <main className="m2-chat">
      <header className="m2-header"><div><h1>{ui('联系服务助手','Contact support')}</h1><p>{ui('查询订单、补充问题或申请人工协助','Check an order, ask a question or talk to staff.')}</p></div>
        <div className="m2-order-control" onKeyDown={e=>{
          if(e.key==='Escape' && orderOpen){setOrderOpen(false);orderTrigger.current?.focus();}
        }}>
          <button ref={orderTrigger} disabled={working || !state} type="button" aria-expanded={orderOpen} onClick={()=>setOrderOpen(!orderOpen)}>
            <span aria-hidden="true">▤</span> {order ? order.label : ui('选择订单','Choose order')} <span aria-hidden="true">⌄</span>
          </button>
          {orderOpen && state && <div className="m2-order-pop"><OrderChooser english={english} state={state} choose={choose} disabled={working}/></div>}
        </div>
      </header>
      <div className="m2-history" ref={history} onScroll={e=>{
        const node=e.currentTarget; stick.current=node.scrollHeight-node.scrollTop-node.clientHeight<110;
        setAtEnd(stick.current);
      }}>
        <div className="m2-thread" aria-label={ui('会话消息','Conversation')}>
          {!visible.length && <div className="m2-welcome">
            <span className="m2-assistant-icon" aria-hidden="true">R</span>
            <h2>你好，有什么可以帮你？</h2>
            <p>可以直接说遇到的问题。有订单的话，也可以先选择要咨询的商品。</p>
            <div className="m2-suggestions"><button onClick={()=>{setText('我的订单送到哪里了？');input.current?.focus();}}>查询配送进度</button>
              <button onClick={()=>{setText('我想先了解能不能换货。');input.current?.focus();}}>咨询换货</button></div>
          </div>}
          {visible.map(event=>{
            if (event.kind === 'offer') return event.seq === offer?.seq ?
              <React.Fragment key={event.seq}>{controls()}</React.Fragment> : null;
            if (event.kind === 'business_request' && event.business) return <RequestReceipt
              key={event.business.request_id} initial={event.business} en={en}
              revision={state?.revision ?? event.seq}/>;
            if (event.kind === 'service_fact' && event.fact?.in_reply) return <details className="m2-fact" key={event.seq}
              data-fact={event.fact.key} data-seq={event.seq}>
              <summary>{en?'Supporting record':event.fact.key === 'billing' ? factLabels.billing : (factLabels[event.fact.key]??'业务记录')+'依据'}</summary>
              <p>{(en && event.fact.text_en) || event.fact.text} {en && event.fact.ordered_variant}</p><small>{[event.fact.order,source(event.fact.source),event.fact.as_of].filter(Boolean).join(' · ')}</small>
            </details>;
            if (event.kind === 'service_fact' && event.fact) return <article className="m2-fact" key={event.seq}
              data-fact={event.fact.key} data-seq={event.seq}>
              <header><strong>{english?(enFacts[event.fact.key]??'Record'):(factLabels[event.fact.key]??'业务记录')}</strong><span>{event.fact.order}</span></header>
              <p>{(en && event.fact.text_en) || event.fact.text}</p><small>{source(event.fact.source)} · {event.fact.as_of}</small>
            </article>;
            if (event.kind !== 'message') return <div className="m2-timeline-note" key={event.seq}>
              <span aria-hidden="true">·</span> {event.kind === 'object' ? ui('当前订单 · ','Current order · ')+event.label : event.text}
            </div>;
            return <div className={'m2-message m2-'+event.author} key={event.seq}>
              {event.author !== 'customer' && <span className="m2-assistant-icon" aria-hidden="true">{event.author === 'staff' ? '人' : 'R'}</span>}
              <div><div className="m2-message-meta">{event.author === 'customer' ? ui('你','You') : event.author === 'staff' ? ui('本地客服','Staff') : ui('服务助手','Assistant')}
                <time dateTime={event.time}>{TIME.format(new Date(event.time))}</time></div>
              <p>{event.text}</p></div>
            </div>;
          })}
          {!offer && controls()}
          {progress && <div className="m2-progress" role="status"><span className="m2-spinner" aria-hidden="true"/>{progress.text}</div>}
        </div>
      </div>
      <footer className="m2-footer">
        {!atEnd && <button type="button" className="m2-latest" onClick={()=>{
          stick.current=true;setAtEnd(true);
          if(history.current) history.current.scrollTop=history.current.scrollHeight;
        }}>{ui('回到最新消息','Latest message')} ↓</button>}
        {!connected && <p className="m2-notice" role="status">{ui('连接中断，正在尝试恢复会话。','Reconnecting to this chat…')}</p>}
        {error && <p className="m2-error" role="alert">{error}</p>}
        <form className="m2-compose" onSubmit={send}>
          <textarea ref={input} value={text} aria-label={ui('输入消息','Message')} placeholder={ui('输入咨询内容或补充情况…','Ask a question or add details…')} rows={2}
            maxLength={2000} onChange={e=>setText(e.target.value)} onKeyDown={e=>{
              if(e.key==='Enter' && !e.shiftKey && !e.nativeEvent.isComposing){e.preventDefault(); if (!disabled) e.currentTarget.form?.requestSubmit();}
            }}/>
          <button className="m2-primary" type="submit" disabled={disabled || !text.trim() || !state}>{ui('发送','Send')} <span aria-hidden="true">↗</span></button>
        </form>
        <div className="m2-footer-note"><span>{visibleStatus && !hasStatusInThread ? visibleStatus : ui('演示环境 · 不会修改真实订单','Demo only. Real orders are unaffected.')}</span>
          {state?.route!=='human' && <button type="button" onClick={()=>perform('human')} disabled={disabled || !state || (!!state.status && state.status!=='withdrawn')}>{t('转人工','Ask staff')}</button>}
        </div>
      </footer>
    </main>
  </div>;
}

import {LinkedReadings, readingTitle, TurnLimits, type TurnLimit, type ExchangeContext, type ReplyStep} from './relay-linked-readings';

type Ticket = {id: string; label: string; status: string; preview: string};
type StaffDetail = {ticket: string; label: string; object: string; original: string; subsequent: string[]; intent: Intent;
  turn_limits?:TurnLimit[]; exchange_context?:ExchangeContext[]; material: {status: string} | null; analysis: {complaint_relations?:{name:string;evidence:string[];event?:{task_id?:string;history?:ReplyStep[];mentions?:{turn:number;quote:string}[];change_span?:{turn:number;quote:string}|null}}[]; issues: {issue_id: string; object_name: string; business_process: string;
    sentiment: string; evidence: string[]}[]} | null; verification: {text: string; at: string} | null; revision: number;
  version: number; workflow: string; status: string; business?: BusinessRequest | null; review: {approved: boolean; version: number; approved_revision: number | null}; quality: {status: string; safety_review_required: boolean;
  findings: {finding_id: string; code: string; quote: string}[]}; draft: {body: string} | null; receipt: {receipt_id:string} | null; taken: boolean};
const CHECKS = {facts_evidence: '事实和证据可核查', authority_privacy: '处理范围和权限正确', all_issues: '保留当前诉求及条件', safety:'已经处理安全注意事项'};

export function StaffDesk({showConversation}: {showConversation: () => void}) {
  const [list, setList] = useState<Ticket[]>([]);
  const [item, setItem] = useState<StaffDetail>();
  const [query, setQuery] = useState('');
  const [editor, setEditor] = useState('');
  const [checked, setChecked] = useState<Record<string, boolean>>({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<'analysis' | 'evidence'>('analysis');
  const selection = useRef(0);
  const edits = useRef(new Map<string, {revision: number; body: string}>());
  const requested = useRef(new URLSearchParams(location.search).get('ticket'));

  async function refresh() {
    const data = await request<{tickets: Ticket[]}>('/api/chat-staff/tickets');
    setList(data.tickets);
    return data.tickets;
  }

  function apply(next: StaffDetail) {
    setItem(next);
    const edit = edits.current.get(next.ticket);
    setEditor(edit?.revision === next.revision ? edit.body : next.draft?.body ?? '');
    setChecked({});
  }

  async function select(id: string, reveal = true) {
    const generation = ++selection.current;
    setLoading(true);
    setError('');
    try {
      const next = await request<StaffDetail>('/api/chat-staff/tickets/' + id);
      if (selection.current !== generation) return;
      apply(next);
      setTab('analysis');
      const url = new URL(location.href);
      url.searchParams.set('view', 'chat');
      url.searchParams.set('ticket', id);
      history.replaceState({}, '', url);
      if (reveal) showConversation();
    } catch (reason) {
      if (selection.current === generation) setError(messageOf(reason));
    } finally {
      if (selection.current === generation) setLoading(false);
    }
  }

  useEffect(() => {
    let active = true;
    refresh().then(tickets => {
      if (!active) return;
      const id = requested.current ?? tickets[0]?.id;
      if (id) void select(id, !!requested.current);
      else setLoading(false);
    }).catch(reason => {
      if (active) { setError(messageOf(reason)); setLoading(false); }
    });
    return () => { active = false; selection.current++; };
  }, []);

  async function refreshDesk() {
    setBusy(true);
    setError('');
    try {
      const tickets = await refresh();
      const id = item?.ticket ?? tickets[0]?.id;
      if (id) await select(id, false);
    } catch (reason) { setError(messageOf(reason)); }
    finally { setBusy(false); }
  }

  function edit(body: string) {
    if (!item) return;
    edits.current.set(item.ticket, {revision: item.revision, body});
    setEditor(body);
  }

  async function update(action: string) {
    if (!item || busy || loading) return;
    setBusy(true);
    setError('');
    try {
      const next = await request<StaffDetail>('/api/chat-staff/tickets/' + item.ticket,
        {action, revision: item.revision, operation: crypto.randomUUID(),
          ...(action === 'save_edit' ? {body: editor} : action === 'approve' ? {checks: checked} :
            action === 'reserve_exchange' ? {checks: {exchange_condition_verified:true}} : {})});
      if (action === 'save_edit' || next.receipt) edits.current.delete(item.ticket);
      else if (edits.current.has(item.ticket)) {
        edits.current.set(item.ticket, {revision: next.revision, body: editor});
      }
      apply(next);
      await refresh();
    } catch (reason) { setError(messageOf(reason)); }
    finally { setBusy(false); }
  }

  const checklist = Object.entries(CHECKS).filter(([key]) => key !== 'safety' || item?.quality.safety_review_required);
  const findings = [...new Map(item?.quality.findings.map(finding => [finding.code + ':' + finding.quote, finding])).values()];
  const visible = list.filter(ticket => (ticket.label + ' ' + ticket.preview).toLowerCase().includes(query.trim().toLowerCase()));
  const disabled = busy || loading;
  const dirty = !!item?.draft && editor !== item.draft.body;
  const verification = item?.verification;
  const canReview = !!item?.draft && item.taken && !!item.verification && !item.receipt && !item.review.approved;

  return <>
    <aside className="b5-list">
      <header><div><h1>客户会话</h1><span>Relay / 客户支持</span></div>
        <button aria-label="刷新客户会话" onClick={() => void refreshDesk()} disabled={disabled}><Icon name="refresh" size={17}/></button>
      </header>
      <div className="b5-search"><Icon name="search" size={16}/>
        <input aria-label="搜索客户会话" placeholder="搜索商品或客户留言" value={query} onChange={e => setQuery(e.target.value)}/>
      </div>
      <div className="b5-list-meta"><span>{visible.length} 个会话</span><span>最近活动 ↓</span></div>
      <div className="b5-conversations">
        {visible.map(ticket => <button key={ticket.id} className={'b5-case' + (item?.ticket === ticket.id ? ' selected' : '')}
          aria-current={item?.ticket === ticket.id} disabled={busy} onClick={() => void select(ticket.id)}>
          <span className="b5-avatar"><Icon name="chat" size={17}/></span>
          <div className="b5-case-text"><div className="b5-case-top"><b>{ticket.label}</b></div>
            <p>{ticket.preview}</p><div className="b5-case-bottom"><Tag>{STATUS[ticket.status] ?? ticket.status}</Tag></div>
          </div>
        </button>)}
        {!loading && visible.length === 0 && <div className="b5-empty"><Icon name="inbox" size={28}/>
          <b>{query ? '暂无匹配会话' : '暂无客户会话'}</b>
          <p>{query ? '试试其他搜索词。' : '客户登记核查或请求人工后，会话会出现在这里。'}</p>
        </div>}
      </div>
      <footer><span className="b5-status-dot"/>本地工作区 <span>外部发送关闭</span></footer>
    </aside>

    <section className="b5-main">
      <header className="b5-conversation-head">
        <div className="b5-title"><Icon name="chat"/><div><h2>{item?.label ?? '客户会话'}</h2>
          <span>{item?.object || (item ? '未绑定订单' : '选择会话以开始处理')}</span></div></div>
        {item && <div className="b5-head-actions"><Tag>{STATUS[item.status] ?? item.status}</Tag>
          {!item.taken && <button disabled={disabled} onClick={() => void update('take_over')}><Icon name="person" size={15}/>接手会话</button>}
          {item.taken && !item.verification && !item.receipt &&
            <button disabled={disabled} onClick={() => void update('verify')}>核对本地记录</button>}
        </div>}
      </header>
      {error && <p className="b5-banner" role="alert">{error}</p>}
      {item ? <>
        <div className="b5-timeline" aria-label="客户消息">
          {[item.original, ...item.subsequent].filter(Boolean).map((message, index) =>
            <article className="b5-message" key={index}><small className="b5-message-caption">{index === 0 ? '客户 · 原始记录' : '客户 · 补充消息'}</small>
              <p className="b5-bubble">{message}</p></article>)}
          {item.receipt && item.draft && <article className="b5-message agent">
            <small className="b5-message-caption">本地客服 · 已回传</small><p className="b5-bubble">{item.draft.body}</p>
          </article>}
        </div>
        {item.receipt ? <div className="b5-compose-footer relay-chat-receipt"><small>本地回复回执 · {item.receipt.receipt_id}</small></div> : item.draft ?
          <div className="b5-composer-wrap"><div className="b5-composer">
            <div className="b5-composer-top"><span><Icon name="chat" size={15}/>客户回复</span>
              <small>{dirty ? '未保存修改' : '版本 ' + item.version + (item.review.approved ? ' · 已审核' : ' · 待审核')}</small></div>
            <textarea aria-label="回复内容" value={editor} onChange={e => edit(e.target.value)} disabled={disabled}/>
            {canReview && <details className="relay-chat-checks"><summary>审核清单</summary>
              <div className="relay-chat-check-items">{checklist.map(([key, label]) => <label key={key}>
                <input type="checkbox" checked={!!checked[key]} disabled={disabled}
                  onChange={e => setChecked({...checked, [key]: e.target.checked})}/>{label}</label>)}</div>
            </details>}
            <div className="b5-compose-footer"><small>仅回传到本地客户会话</small><div>
              {verification && !dirty && editor !== verification.text &&
                <button disabled={disabled} onClick={() => edit(verification.text)}>带入已核事实</button>}
              <button disabled={disabled || !item.taken || !dirty || !editor.trim()} onClick={() => void update('save_edit')}>保存新版回复</button>
              {canReview && <button className="b5-primary" disabled={disabled || dirty || item.quality.status === 'blocked' ||
                !checklist.every(([key]) => checked[key])} onClick={() => void update('approve')}>审核当前版本</button>}
              {item.review.approved && <button className="b5-primary" disabled={disabled || dirty}
                onClick={() => void update('simulate_send')}>回传至客户会话</button>}
            </div></div>
          </div></div> : <div className="b5-compose-footer"><small>当前分析尚无可审核草稿。</small></div>}
      </> : <div className="b5-empty"><b>{loading ? '正在加载客户会话…' : '选择一条客户会话'}</b></div>}
    </section>

    <aside className="b5-copilot" aria-label="客户会话依据">
      <div className="b5-copilot-tabs">
        <button className={tab === 'analysis' ? 'active' : ''} aria-pressed={tab === 'analysis'} onClick={() => setTab('analysis')}><Icon name="spark" size={15}/>会话理解</button>
        <button className={tab === 'evidence' ? 'active' : ''} aria-pressed={tab === 'evidence'} onClick={() => setTab('evidence')}>依据与核查</button>
      </div>
      <div className="b5-copilot-content">
        {item && (tab === 'analysis' ? <>
          <h3 className="b5-section-label">当前处理范围</h3>
          <p><b>{item.intent.goal}</b>{item.intent.size && <> · {item.intent.size}</>}</p>
          {item.intent.condition && <p>{item.intent.condition}</p>}
          {item.business && <article className="b5-evidence">
            <h3>售后核查申请</h3><p>{item.business.status_text}</p><small>{item.business.request_id} · {item.business.receipt_id}</small>
            {item.business.can_reserve && <p><button type="button" disabled={disabled}
              onClick={()=>void update('reserve_exchange')}>确认未穿洗且吊牌完整，预留一件</button></p>}
          </article>}
          {verification && <article className="b5-evidence"><h3>核查结果</h3><p>{verification.text}</p></article>}
          {item.analysis?.issues.map(issue => <article className="b5-evidence" key={issue.issue_id}>
            <h3>{issue.object_name}</h3><p>{chatLabel(issue.business_process)} · {ISSUE_SENTIMENT[issue.sentiment] ?? "情绪待明确"}</p>
          </article>)}
          {item.quality.status === 'blocked' && findings.map(finding =>
            <p className="b5-rule-note" key={finding.finding_id}>请核对这段文字{finding.quote ? '「' + finding.quote + '」' : ''}。</p>)}
        </> : <>
          <h3 className="b5-section-label">凭证与本地记录</h3>
          <TurnLimits items={item.turn_limits} exchange={item.exchange_context}/>
          {item.analysis?.complaint_relations?.flatMap(row=>row.event?.history?.map(step=>
            <details key={row.event?.task_id+'-'+step.turn} className="b5-evidence relay-turn-evidence">
              <summary>第 {step.turn} 轮 · {row.name} · {readingTitle(step)}与答复</summary>
              <LinkedReadings step={step} event={row.event} fallback={row.evidence}/>
              {step.spans.map((span,i)=><blockquote key={i}>{span.text}</blockquote>)}
              {!step.spans.length&&<p>未定位到对应答复</p>}
            </details>)||[])}
          <p>{item.material?.status === 'received' ? '已收到照片，内容待核' :
            item.material?.status === 'unavailable' ? '客户暂时无法提供照片' : '尚未提供照片'}</p>
          {item.material?.status === 'received' && <details className="relay-chat-attachment"><summary>查看已收到的照片</summary>
            <img loading="lazy" alt="客户为这笔订单附上的照片" src={'/api/chat-staff/tickets/' + item.ticket + '/material'}/>
          </details>}
          {item.verification && <article className="b5-evidence"><h3>核查结果</h3><p>{item.verification.text}</p></article>}
          {item.analysis?.issues.filter(issue=>!item.analysis?.complaint_relations?.some(row=>
            row.event?.history?.length&&row.name===issue.object_name&&row.evidence.join()===issue.evidence.join()
          )).map(issue => <article className="b5-evidence" key={issue.issue_id}>
            <h3>{issue.object_name} · 原文依据</h3><p>{issue.evidence.join('\n')}</p>
          </article>)}
        </>)}
      </div>
      <footer><Icon name="check" size={14}/>人工审核后才可回传</footer>
    </aside>
  </>;
}

const ISSUE_SENTIMENT: Record<string, string> = {positive: '正向', negative: '负向', neutral: '中性', mixed: '混合'};

export function RoleWorkspace({role,staff}: {role: Role; staff: React.ReactNode}) {
  const [verified,setVerified] = useState(false);
  const [code,setCode] = useState('');
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  useEffect(()=>{request<Record<Role,boolean>>('/api/chat-access').then(data=>setVerified(data[role]))
    .catch(reason=>setError(messageOf(reason)));},[role]);
  async function unlock(e: FormEvent) {
    e.preventDefault(); setError(''); setBusy(true);
    try { await request('/api/chat-access',{role,code}); setVerified(true); setCode(''); }
    catch(reason) {setError(messageOf(reason));}
    finally {setBusy(false);}
  }
  if(verified) return role==='staff' ? <>{staff}</> :
    <><div className="m2 m2-top"><Wordmark/><span>管理洞察 · 只读</span><a href="/staff/">客服工作台 ↗</a></div>
      <Insights defaultSource="b8-r5-audited" chatOverview={<ChatInsights/>}/></>;
  return <main className="m2 m2-lock"><form onSubmit={unlock}><Wordmark/>
    <h1>{role==='staff'?'客服工作台':'管理洞察'}</h1><p>输入本地工作台访问码。</p>
    <label>访问码<input type="password" value={code} onChange={e=>setCode(e.target.value)} autoComplete="off" required/></label>
    {error&&<p className="m2-error" role="alert">{error}</p>}
    <div className="m2-actions"><a href="/customer/">返回客户会话</a>
      <button className="m2-primary" disabled={busy||!code}>进入工作台</button></div>
  </form></main>;
}
