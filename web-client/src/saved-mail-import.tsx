import React,{useState} from 'react';
import {api} from './api';

export function ImportSaved(){
 const [busy,setBusy]=useState(false),[message,setMessage]=useState('');
 async function load(){setBusy(true);try{const r=await api<{imported:number;present?:number}>('/api/b8/import',{identity:'P5B8_SAVED_REAL_CHAIN'});setMessage(r.imported ? '已载入'+r.imported+'封已保存邮件；刷新会话查看。' : r.present ? '收件箱已有 '+r.present+' 封保存邮件。' : '没有可载入的保存邮件。')}catch(e){setMessage(String(e))}finally{setBusy(false)}}
 return <div><button disabled={busy} onClick={load} title="载入已保存的合成邮件与真实分析，不调用模型">{busy?'载入中':'载入邮件'}</button>{message&&<small role="status">{message}</small>}</div>
}
