from copy import deepcopy
from unittest import TestCase
from src.application.relay_v4_staff import staff_summary


class StaffSummaryTests(TestCase):
    def setUp(self):
        self.subject = 'Order 3 Email please'
        self.turns = ['袖子开线了。枕巾能机洗吗？', '我是问枕套。']
        self.trace = {
            'complaint_relations': [
                dict(name='外套',kind='complaint',evidence=['袖子开线了。'],turn=1,start=0,end=6,state='current'),
                dict(name='枕巾',kind='inquiry',evidence=['枕巾能机洗吗？'],turn=1,start=6,end=13,state='corrected'),
                dict(name='枕套',kind='inquiry',evidence=['我是问枕套。'],turn=2,start=0,end=6,state='current')],
            'decision':{'v4':{'limits':[dict(quote='Email please',source='subject',start=8,end=20)]}}}

    def test_grounded_scope_does_not_invent_request(self):
        before=deepcopy(self.trace)
        text=staff_summary(self.trace,self.turns,self.subject)
        self.assertEqual(text,'投诉 · 外套「袖子开线了。」  咨询（已更正）「枕巾能机洗吗？」  咨询「我是问枕套。」  主题限制「Email please」')
        self.assertEqual(self.trace,before)

    def test_no_survivor_when_quote_migrates_or_analysis_missing(self):
        for key,value in [('start',1),('turn',2),('end',99),('evidence',['拟议处理'])]:
            t=deepcopy(self.trace)
            t['complaint_relations'][0][key]=value
            self.assertEqual(staff_summary(t,self.turns,self.subject),'分析不完整，请核对客户原文。')
        for broken in [{},{**self.trace,'analysis_issue':'rejected'}]:
            self.assertIn('核对客户原文',staff_summary(broken,self.turns,self.subject))
        self.assertIn('核对客户原文',staff_summary(self.trace,self.turns,'Email please'))
