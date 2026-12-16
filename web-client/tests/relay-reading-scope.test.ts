import test from 'node:test';
import assert from 'node:assert/strict';
import {personalFit,detailStatus,readingTitle,readStatus,scopeLabel,turnEvidence,type LinkedReading,type ReplyStep} from '../src/relay-reading-scope.ts';

test('Personal fit remains a scoped customer report',()=>{
  assert.equal(personalFit({personal_fit:true}),true);
  assert.equal(personalFit({mentions:[{turn:1,quote:'A shirt'}]}),false);
  assert.equal(personalFit(undefined),false);
});

const order:LinkedReading={index:0,tool:'get_order',sha:'v',order_id:'fixture',line_id:3,text:'',source:'test'};
const step:ReplyStep={turn:1,fields:[0,1],reply_sha:'r',read:'RECORD_READ',spans:[],answer:'ANSWER_LINKED',draft:false};

test('Keep question scope apart from proof of answer or settlement',()=>{
  assert.equal(readingTitle({...step,records:[order,{...order,tool:'get_product'},order]}),'订单规格、商品说明');
  assert.equal(readStatus('NOT_QUERIED'),'未查询');
  assert.equal(detailStatus({...step,detail:{attribute:'print size',state:'UNKNOWN'}}),'字号仍待核实');
  assert.equal(detailStatus({...step,detail:{attribute:'material proportion',state:'DESCRIPTION_ONLY'}}),'成分比例需对照商品说明核实');
  assert.equal(detailStatus(step),'');
});

test('Unbound lines and order-level payment capability have different meanings',()=>{
  const payment={...order,tool:'payment_record_scope',line_id:null};
  assert.equal(readingTitle({...step,records:[payment]}),'账单核实范围');
  assert.equal(scopeLabel(payment),'订单级核实范围');
  assert.equal(scopeLabel({...order,line_id:null}),'未绑定订单行');
  assert.equal(scopeLabel(order),'订单行 3');
});

test('Quote coordinates include redundant excerpts and emoji but never other turns',()=>{
  const correction={turn:3,quote:'撤回',start:0,end:2};
  const event={mentions:[
    {turn:1,quote:'首问',start:0,end:2},
    {turn:2,quote:'比例',start:2,end:4},
    {turn:2,quote:'🟦问比例？',start:0,end:5},
    {turn:2,quote:'比例',start:9,end:11},
    correction],change_span:correction};
  assert.deepEqual(turnEvidence(event,2),['🟦问比例？','比例']);
  assert.deepEqual(turnEvidence(event,3),['撤回']);
  assert.deepEqual(turnEvidence(event,4),[]);
  assert.deepEqual(turnEvidence({...event,mentions:[]},3),['撤回']);
});
