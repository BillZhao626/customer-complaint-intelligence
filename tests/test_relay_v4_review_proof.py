"""Review guidance must be a single verified field. A fallback cannot claim invisible words."""
from copy import deepcopy
from unittest import TestCase

from src.application.relay_v4 import finish, guard, planned_reply
from src.application.relay_v4_contract import review_with_limit
from src.domain.contracts import digest


class ReviewProof(TestCase):
    def setUp(self):
        self.hint='问题部位的照片'
        self.decline='请不要让我重现故障拍视频。'
        self.text=[self.decline+'需要拍什么位置？']
        self.order=dict(id='local',line_items=[dict(line_id=1,sku='L-1',name='阅读灯',product_id='LAMP',variant='标准款')],
                        line_services={1:dict(policy=dict(id='A',evidence_hint=self.hint))})
        self.fact=dict(key='policy',source='Relay Store 业务记录',text_en='',as_of='2026-09-01',tool='get_policy',order_id='local',line_id=1,field='evidence_hint',policy_id='A',
                       lookup_state='FOUND',value='review_hint',text='核查可参考问题部位的照片。')
        state=dict(texts=self.text,turn=1,limits=[dict(turn=1,start=0,end=len(self.decline),quote=self.decline)],
            tasks=[dict(id=1,task='q',field='evidence',kind='inquiry',hint=self.hint,facts=[0],words='拍什么位置',
                        change='none',state='FOUND')])
        self.route=dict(bound_order='local',route='direct',v4=state,question_reads=[
            dict(concern_id='q',line=1,sku='L-1',property='evidence',facts=[0],question='拍什么位置',state='FOUND')])

    def test_no_claim_of_reproduction_or_approval(self):
        check=lambda:review_with_limit(self.route,[self.fact],'zh',self.order)
        self.assertIn(self.hint,check())
        self.assertTrue(guard('[1] 请再拍一个故障视频。',self.text,[self.fact],deepcopy(self.route),'chat','zh',self.order).issue)
        self.assertIsNone(planned_reply(dict(decision=deepcopy(self.route),service_facts=[self.fact]),
                          self.text,'zh','chat',self.order,lambda *args,**kwargs:'unsupported_claim'))
        for field,bad in [('line_id',2),('policy_id','B'),('order_id','other'),('lookup_state','UNKNOWN')]:
            self.assertIsNone(review_with_limit(self.route,[dict(self.fact,**{field:bad})],'zh',self.order))
        self.route['v4']['limits'][0]['end']-=1
        self.assertIsNone(check())

    def test_only_displayed_verified_field_can_be_linked(self):
        def link(reply,fact):
            step=dict(turn=1,fields=[0],evidence_hashes=[digest(self.fact)])
            event=dict(task_id='q',line_id=1,order='local',history=[step])
            trace=dict(decision=deepcopy(self.route),service_facts=[fact],output_issue='unsupported_claim',
                       complaint_relations=[dict(event=event)],reply=reply)
            finish(trace,self.text)
            return step
        self.assertEqual(link(self.fact['text'],self.fact)['answer_source'],'verified_fallback')
        self.assertEqual(link('待核实',self.fact)['answer'],'UNVERIFIED')
        self.assertEqual(link(self.fact['text'],dict(self.fact,line_id=2))['answer'],'UNVERIFIED')
        self.assertEqual(link('额外要求。'+self.fact['text'],self.fact)['answer'],'UNVERIFIED')
