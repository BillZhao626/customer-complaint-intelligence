type Quote = {turn:number;quote:string;start?:number;end?:number};
export type ReadingEvent = {personal_fit?:boolean;mentions?:Quote[];change_span?:Quote|null};
// The historic negative_experience bucket also holds neutral personal reports.
export function personalFit(event?:ReadingEvent) {
  return event?.personal_fit===true;
}

export type LinkedReading = {
  index:number; tool:string; sha:string; order_id:string; line_id:number|null; text:string; source:string;
  as_of?:string; sku?:string; variant?:string; ordered_variant?:string;
};
export type ReplyStep = {
  turn:number; answer:string; read:string; draft:boolean; spans:{text:string}[]; fields:number[];
  target?:string; reply_sha:string; records?:LinkedReading[];
  detail?:{attribute:string;state:string};
};

const fields:Record<string,string>={
  get_garment_measurements:'成衣尺寸', check_exchange_inventory:'换码库存', get_order:'订单规格',
  get_product:'商品说明', check_policy:'售后期限', get_policy:'核查材料', get_return_postage:'退货邮费',
  check_inventory:'库存', check_size_exchange_policy:'换码条件', payment_record_scope:'账单核实范围',
};

const states:Record<string,string>={
  NEEDS_OBJECT:'待确认商品', RECORD_READ:'已读取记录', FOUND:'取得字段', NOT_FOUND_IN_SCOPE:'本次查询未找到',
  UNKNOWN:'结果待核实', NOT_QUERIED:'未查询', NOT_ACCESSIBLE:'本入口无法核实',
};

export const readStatus = (key:string) => states[key] || '待核实';

export function readingTitle(step:ReplyStep) {
  const labels=step.records?.map(row=>fields[row.tool] || '业务依据');
  return labels?.length ? [...new Set(labels)].join('、') : step.fields.length ? '待核实依据' : '原话';
}

export function scopeLabel(row:LinkedReading) {
  if (row.line_id!=null) return '订单行 '+row.line_id;
  return row.tool==='payment_record_scope' ? '订单级核实范围' : '未绑定订单行';
}

const attributes:Record<string,string>={
  'print size':'字号', 'large-print edition availability':'大字版供应情况', illustrations:'插图',
  'requested measurements':'所问尺寸', 'wash temperature':'水温', 'material grade':'材质等级', 'material proportion':'成分比例',
};

export function detailStatus(step:ReplyStep) {
  if (!step.detail) return '';
  const label=step.detail.attribute.split(' and ').map(k=>attributes[k]||'所问属性').join('、');
  if (step.detail.state==='UNKNOWN') return label+'仍待核实';
  if (step.detail.state==='DESCRIPTION_ONLY') return label+'需对照商品说明核实';
  return '';
}

// Collapse nested highlights only if both their offsets and words agree. Offsets in SQLite
// count Unicode code points. Keep a second occurrence at a different position or turn.
export function turnEvidence(event:ReadingEvent | undefined, turn:number) {
  const spans=[...(event?.mentions||[]),event?.change_span].filter(
    (s):s is Quote=>!!s && s.turn===turn && !!s.quote);
  return spans.filter((s,i)=>!spans.some((p,j)=>{
    if (i===j) return false;
    if (p.start===s.start && p.end===s.end && p.quote===s.quote) return j<i;
    if (p.start==null || p.end==null || s.start==null || s.end==null ||
        p.start>s.start || p.end<s.end || p.end-p.start<=s.end-s.start) return false;
    return Array.from(p.quote).slice(s.start-p.start,s.end-p.start).join('')===s.quote;
  })).map(s=>s.quote);
}
