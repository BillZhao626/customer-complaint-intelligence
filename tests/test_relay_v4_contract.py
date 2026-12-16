"""Do not infer missing records, access, action or intent from a response."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock
from src.application import relay_v4 as product, relay_v4_contract as contract
from src.application import relay_v4_authority as custody
from src.application.relay_v4_analysis import anchors, Changes, compile_delta
from src.application.relay_intelligence import complaint_relations
from src.application.relay_pilot import draft


def comparison(text, *, other=16, elapsed=3, mode='chat', separate=False):
    line=dict(product_id='MUG',name='保温杯',line_id=7,sku='MUG-A',variant='black',quantity=1)
    policy=dict(id='LOCAL',return_days=16,exchange_days=other)
    order=dict(id='LOCAL-10',label='test',line_items=[line],entry='open',
        service=dict(source='test',as_of='2026-12-01'),
        line_services={7:dict(policy=policy,days_from_delivery=elapsed)})
    spans=anchors([text])[1]
    changes=Changes(items=[dict(role='question',sku=line['sku'],subject='after_sales',topic='other',
        tone='neutral',read=field,clause=1,words=word) for field,word in (
            [('return','return'),('exchange','exchange')] if separate else [('return',spans[1]['quote'])])])
    plan=compile_delta(changes,[text],spans,order,[])
    facts,decision=product.resolve(plan,order,[],dict(route='direct'),mode,None)
    trace=dict(service_facts=facts,decision=decision,analysis_issue=None,locale='en',plan=plan.model_dump(),
               complaint_relations=complaint_relations(plan,[text]))
    return order, trace


class EvidenceContract(TestCase):
    def test_tool_identity_is_not_established_by_a_matching_target(self):
        fields=['stock','price','dimensions']
        entries=[('check_exchange_inventory','available'),('check_size_exchange_policy','price_comparison'),
                 ('get_garment_measurements','garment_size')]
        for i,key in enumerate(fields):
            request=contract.Request('order',2,'sku',key,'XS')
            for j,(tool,value) in enumerate(entries):
                row=dict(order_id='order',line_id=2,variant='XS',tool=tool,value=value,sku='variant')
                self.assertEqual(request.accepts(row),i==j)
                self.assertFalse(request.accepts(dict(row,variant='L')))
                self.assertFalse(request.accepts(dict(row,tool='unknown')))

    def test_measurement_requires_a_supported_property_and_the_correct_target_sku(self):
        order=dict(id='order',line_services={2:dict(availability_records=[dict(sku='variant',variant='XS')])})
        line=dict(sku='sku',line_id=2,category='apparel')
        def ask(*words):
            return contract.Request.for_event(dict(order='order',line_id=2,sku='sku',property='dimensions',
                target='XS',mentions=[dict(quote=q,turn=i) for i,q in enumerate(words,1)]))
        fake=Mock()
        for item in [ask('The waist on XS?'),ask('XS 袖长是多少？'),ask('my chest is 95 cm')]:
            self.assertEqual(item.lookup(fake,None,order,line,False,[]),([],'NOT_ACCESSIBLE'))
        fake.assert_not_called()
        query=ask('L 的成衣胸围是多少？','说错了，是 XS。')
        row=dict(order_id='order',line_id=2,variant='XS',tool='get_garment_measurements',value='garment_size')
        fake.return_value=([dict(row,sku='same label, wrong item')],'FOUND')
        self.assertEqual(query.lookup(fake,None,order,line,False,[]),([],'UNKNOWN'))
        fake.return_value=([dict(row,sku='variant')],'FOUND')
        self.assertEqual(query.lookup(fake,None,order,line,False,[])[1],'FOUND')

    def test_a_correction_can_inherit_the_question_but_not_its_old_sku_or_answer(self):
        original=dict(task_id='first',property='dimensions',target='L',order='demo',line_id=2,sku='item',
                      mentions=[dict(turn=1,quote='The chest measurement in L?')])
        now=dict(original,task_id='second',target='S',attribute_from='first',
                 mentions=[dict(turn=2,quote='I meant S for that.')])
        actual=contract.Request.for_event(now,original)
        self.assertEqual((actual.target,actual.attribute),('S','chest_cm'))
        for change in (dict(order='other'),dict(task_id='third'),dict(line_id=1),dict(sku='other'),
                       dict(property='stock')):
            self.assertNotEqual(contract.Request.for_event(now,dict(original,**change)).attribute,'chest_cm')
        for quote in ('Sorry, I meant the sleeves in S.', '那 S 的腰围呢？'):
            changed=dict(now,mentions=[dict(turn=2,quote=quote)])
            self.assertEqual(contract.Request.for_event(changed,original).attribute,'unsupported')

    def test_measurements_do_not_depend_on_enrollment_or_exchange_eligibility(self):
        import sqlite3
        from src.infrastructure.relay_exchange import garment_record
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        db.executescript("""
            create table store_order_items(order_id,line_id,sku_id);
            create table store_skus(id,product_id,variant);
            create table store_garment_measurements(sku_id,chest_cm);
            insert into store_order_items values ('one',1,'a');
            insert into store_skus values ('a',1,'S'),('b',1,'M'),('c',2,'M'),('d',1,'XL');
            insert into store_garment_measurements values ('a',80),('b',90),('c',95);
        """)
        self.assertEqual(garment_record(db,'one',1,'a','S')[0]['chest_cm'],80)
        self.assertEqual(garment_record(db,'one',1,'a','M')[0]['chest_cm'],90)
        for args in [('other',1,'a','S'),('one',2,'a','M'),('one',1,'c','M'),
                     ('one',1,'a','XL'),('one',1,'a','XS')]:
            self.assertEqual(garment_record(db,*args),(None,'NOT_FOUND_IN_SCOPE'))

    def test_scope_before_access(self):
        request=contract.Request('abc',1,'blue-2','stock','XL')
        line=dict(sku='blue-2',line_id=1)
        fetch=Mock()
        for order, obj, blocked, state in [(dict(id='def'),line,False,'NEEDS_OBJECT'),
                (dict(id='abc'),line,True,'NOT_QUERIED'),(dict(id='abc'),dict(line,sku='blue-3'),False,'NEEDS_OBJECT')]:
            self.assertEqual(request.lookup(fetch,None,order,obj,blocked,[]),([],state))
        fetch.assert_not_called()
        for change in [dict(line_id=2),dict(order_id='different'),dict(variant='XXL')]:
            f=dict(order_id='abc',line_id=1,variant='XL',tool='check_exchange_inventory')
            fetch.return_value=([dict(f,**change)],'FOUND')
            self.assertEqual(request.lookup(fetch,None,dict(id='abc'),line,False,[]),([],'UNKNOWN'))

    def test_delivery_of_distinct_rules_once(self):
        for plain in ['By when can I request a return or an exchange?',
            'Can you compare exchange versus return deadlines?',
            'What are the time limits for returns & exchanges?',
            '退货与换货各自的时限是多久？']:
            with self.subTest(text=plain):
                order,trace=comparison(plain,other=9)
                route=trace['decision']
                self.assertEqual(len({x['concern_id'] for x in route['question_reads']}),2)
                locale='en' if plain.isascii() else 'zh'
                reply=product.planned_reply(trace,[plain],locale,'chat',order)
                self.assertIsNotNone(reply)
                self.assertEqual([reply.count(k) for k in ('16','9')],[1,1])
                self.assertIsNone(trace['reply_run'])
                trace['reply']=reply
                product.finish(trace,[plain])
                spans=[r['event']['history'][-1]['spans'] for r in trace['complaint_relations']]
                self.assertEqual(spans[0],spans[1])
                self.assertTrue(spans[0])

    def test_separate_model_rows_do_not_duplicate(self):
        text='How long do I have for a return or exchange?'
        order,trace=comparison(text,separate=True)
        self.assertEqual(len(trace['decision']['question_reads']),2)
        result=product.planned_reply(trace,[text],'en','chat',order)
        self.assertEqual(result.count('16'),1)
        self.assertEqual(result.count('item check'),1)

    def test_no_pending_action_no_claim_of_approval(self):
        text='How many days for an exchange or a return?'
        order,t=comparison(text,mode='email')
        provider=Mock()
        draft(provider,'test',t,[text],'stub','email',fidelity=True,order=order,claim_guard=product.guard,strict=True)
        provider.invoke.assert_not_called()
        self.assertIn('depends',t['reply'])
        self.assertEqual(t['draft_source'],'verified_policy')
        self.assertFalse(t['decision']['v4']['actions'])
        self.assertIsNone(t['reply_run'])

    def test_boundaries(self):
        for text in ('When can I return instead of exchange?', 'Not a return and exchange deadline question.',
                     'What is the postage cost for returns and exchanges?',
                     'How long for an exchange and return if my order is late?',
                     '退货和换货的运费多久退回？'):
            order,t=comparison(text)
            self.assertIsNone(product.planned_reply(t,[text],'en','chat',order))
        text='What are the deadlines for a return or exchange?'
        for kw in [dict(other=None),dict(elapsed=18),dict(elapsed=None)]:
            order,t=comparison(text,**kw)
            self.assertIsNone(product.planned_reply(t,[text],'en','chat',order))
        order,t=comparison(text)
        for patch in [dict(policy_action='return'),dict(order_id='wrong'),dict(policy_days=40),dict(line_id=3),dict(policy_id='different')]:
            altered=deepcopy(t)
            altered['service_facts'][1].update(patch)
            self.assertIsNone(product.planned_reply(altered,[text],'en','chat',order))
        for key,value in [('route','confirm'),('intent',{'kind':'return'})]:
            altered=deepcopy(t)
            altered['decision'][key]=value
            self.assertIsNone(product.planned_reply(altered,[text],'en','chat',order))
        order['line_services'][7]['policy']['return_days']=7
        self.assertIsNone(product.planned_reply(t,[text],'en','chat',order))

    def test_customer_evidence_acknowledged_once(self):
        items=[dict(customer_material=dict(receipt='not established',non_upload={'turn':1},medium='photo'))]
        message='您说有照片，但还没发给我们。'
        self.assertEqual(custody.include_holder(message,items,'zh'),message)
        self.assertIn('还没上传',custody.include_holder('建议准备照片。',items,'zh'))

    def test_distinguish_restricted_from_missing(self):
        restricted = dict(kind='inquiry',state='NOT_QUERIED')
        self.assertTrue(contract.false_absence('There are no store records.',[restricted]))
        self.assertTrue(contract.false_absence('没有找到商品记录。',[dict(restricted,state='NOT_ACCESSIBLE')]))
        self.assertFalse(contract.false_absence('I have not checked this.',[restricted]))
        self.assertFalse(contract.false_absence('There are no records.',[dict(restricted,state='NOT_FOUND_IN_SCOPE')]))

    def test_both_reads_without_duration_token_but_no_preformatted_answer(self):
        text='Can you compare the policies for returns and exchanges?'
        order,t=comparison(text)
        self.assertEqual(set(x['property'] for x in t['decision']['question_reads']),{'return','exchange'})
        self.assertIsNone(product.planned_reply(t,[text],'en','chat',order))

    def test_qualifiers_stay_with_the_question(self):
        from types import SimpleNamespace
        row=SimpleNamespace(state='current',event=dict(order='abc',task_id='s',property='material'))
        plan=SimpleNamespace(_reads=[(row,None,SimpleNamespace(quote=value))
                                    for value in ('cotton percentage','confirm this','confirm this')])
        index=contract.read_index(plan)
        self.assertEqual(index['s'][2],['cotton percentage','confirm this'])


    def test_checked_amount_and_direction_have_one_owner(self):
        from src.application.relay_v4_bindings import price
        line=dict(line_id=7,sku='BASE',name='shirt',product_id='SHIRT',category='apparel',price_cents=6300,variant='L')
        order=dict(id='DEMO',label='Example',line_items=[line],service=dict(as_of='2026-01-01',source='test'),
                   line_services={7:dict(availability_records=[dict(sku='ALT',variant='M')])})
        task=dict(task='choice',id=1,field='price',target='M',kind='inquiry',facts=[0],state='FOUND',
                  change='none',words='What does M cost compared with L?')
        read=dict(concern_id='choice',line=7,sku='BASE',property='price',state='FOUND',facts=[0],target='M')
        state=dict(tasks=[task],actions=[],choices=[],limits=[],turn=1,texts=[task['words']])
        route=dict(bound_order='DEMO',route='direct',v4=state,question_reads=[read])
        for cents,word in ((6000,'less'),(6600,'more'),(6300,'same as')):
            data=dict(order_id='DEMO',line_id=7,price_cents=6300,target_price=cents,same_price=cents==6300,
                      target_sku='ALT',variant='M',terms_id='RULE')
            records,status=price(order,line,'M',data)
            self.assertEqual(status,'FOUND')
            expected=records[0]['text_en']
            self.assertIn(word,expected)
            self.assertEqual(contract.comparison_only(route,records,'en',order),'[1] '+expected)
            provider=Mock()
            trace=dict(decision=deepcopy(route),service_facts=records,locale='en',analysis_issue=None)
            draft(provider,'test',trace,state['texts'],'local','email',fidelity=True,order=order,
                  claim_guard=product.guard,strict=True)
            provider.invoke.assert_not_called()
            self.assertEqual(trace['draft_source'],'verified_price')
            self.assertEqual(trace['reply'],expected)
            self.assertIsNone(trace['reply_run'])
            bad='[1] XL costs ¥31 less. I have refunded you the difference.'
            checked=product.guard(bad,state['texts'],records,route,'email','en',order)
            self.assertIsNone(checked.issue)
            self.assertEqual(checked.text,expected)
            self.assertEqual(checked.edits[0]['task'],'choice')
            for diff in (dict(order_id='elsewhere'),dict(line_id=8),dict(variant='XS'),dict(sku='BAD'),
                         dict(ordered_variant='S'),dict(tool='get_product'),dict(text_en='M is free.'),
                         dict(record_ids=['RULE','OTHER','ALT'])):
                self.assertIsNone(contract.comparison_only(route,[dict(records[0],**diff)],'en',order))
            broken=deepcopy(records)
            broken[0]['evidence_scope']['fields']['target_price_cents']+=1
            self.assertIsNone(contract.comparison_only(route,broken,'en',order))
            for wrong in (dict(concern_id='something'),dict(sku='other'),dict(state='UNKNOWN'),dict(facts=[])):
                self.assertIsNone(contract.comparison_only(dict(route,question_reads=[dict(read,**wrong)]),records,'en',order))
            for extra in (dict(limits=['stop']),dict(actions=['hold']),dict(tasks=[task,task]),dict(turn=2)):
                self.assertIsNone(contract.comparison_only(dict(route,v4=dict(state,**extra)),records,'en',order))

    def test_inaccessible_attribute_never_turns_into_a_negative_lookup(self):
        order=dict(id='test',line_items=[dict(line_id=2,sku='A',category='apparel')])
        task=dict(id=1,kind='inquiry',field='dimensions',target='L',state='NOT_ACCESSIBLE',
                  facts=[],change='none',task='sizing',words='能看一下 L 的肩宽吗？')
        read=dict(concern_id='sizing',property='dimensions',attribute='unsupported',line=2,sku='A',
                  facts=[],state='NOT_ACCESSIBLE',target='L',question=task['words'])
        route=dict(bound_order='test',question_reads=[read])
        value=contract.answer_field(task,route,[],order,'zh')
        self.assertIn('无法查询',value)
        self.assertIn('肩宽',value)
        for key in ('NOT_FOUND_IN_SCOPE','NOT_QUERIED','UNKNOWN','FOUND'):
            route['question_reads']=[dict(read,state=key)]
            self.assertIsNone(contract.answer_field(dict(task,state=key),route,[],order,'zh'))

    def test_payment_claim_is_not_implied_by_an_order_price_comparison(self):
        from src.application.relay_v4_contract import read_index
        order=dict(id='a',line_items=[dict(line_id=7,sku='AAA',variant='XS',name='外套',product_id='P')])
        def build(report,question,feeling='',other='AAA',**overrides):
            turns=[report+' '+question]
            context=dict(role='complaint',read='none',topic='payment',clause=1,words=report,feeling=feeling,
                         subject='billing',tone='negative',sku='AAA')
            query=dict(role='question',read='spec',topic='other',clause=2,words=question,
                       subject='product',tone='neutral',sku=other,target='M')
            raw=Changes(items=[dict(context,**overrides),query])
            return compile_delta(raw,turns,anchors(turns)[1],order,[])
        for q,p in [('Would M cost more?','The jacket cost more than we expected.'),
                    ('换成 M 有差价吗？','这件比预算贵了点。')]:
            for label in ('payment','other','procedure','comfort'):
                test=build(p,q,feeling='unquoted',topic=label)
                self.assertEqual([r.field for r,_,_ in read_index(test).values()],['price'])
                self.assertEqual(test.complaint_intent,'no')
            implicit=build(p,q,feeling='not in source',words='')
            self.assertEqual(implicit.complaint_intent,'no')
            self.assertEqual(implicit._records[0].event['question_context']['quote'],p)
            self.assertEqual(build(p,q,words='unrelated').complaint_intent,'yes')
            state=build(p,q,feeling='unquoted')
            req,=read_index(state).values()
            self.assertEqual(req[0].field,'price')
            self.assertEqual(state.complaint_intent,'no')
            self.assertEqual(state._records[0].event['question_context']['quote'],p)
            self.assertEqual(len(state._records),1)
        for report in ('My statement has two charges, more than expected.',
                       'My bank shows a debit above budget.', 'I was billed twice.',
                       'This cost more than expected and is ridiculous.', 'I expected to pay nothing.', '怎么比我预期多扣了钱？',
                       '这件比预算高，收据上的金额也不对。','I paid more than the advertised price.'):
            for label in ('payment','other','procedure','comfort'):
                plan=build(report,'Would M cost more?',topic=label)
                # Retain an objection even when it does not allege a card debit.
                expected={'price'}
                if report in ('My statement has two charges, more than expected.',
                              'My bank shows a debit above budget.', 'I was billed twice.', '怎么比我预期多扣了钱？'):
                    expected.add('statement_entry')
                self.assertEqual({r.field for r,_,_ in read_index(plan).values()},expected)
                self.assertEqual(plan.complaint_intent,'yes')
        self.assertEqual(build('It was over my budget.','Would M cost more?',feeling='over my budget').complaint_intent,'yes')
        self.assertEqual(build('It was over my budget.','Would M cost more?',other='').complaint_intent,'yes')

    def test_non_catalogue_scope_and_handoff(self):
        from src.application.relay_v4_analysis import restore
        order=dict(id='billing01',label='local',line_items=[dict(line_id=1,sku='CUP',name='水杯',product_id='MUG')])
        texts=['I was charged twice for the cup.', 'Both charges are still there. Can I contact a human agent?']
        previous=None
        for i in (1,2):
            current=texts[:i]
            clauses=anchors(current)[1]
            items=[dict(clause=i,role='complaint',subject='billing',topic='payment',sku='CUP',
                        read='none',tone='neutral',prior=i-1)]
            if i==2:
                items.append(dict(clause=3,role='question',subject='support',topic='other',sku='',read='none',tone='neutral'))
            payload=Changes(items=items,controls=['staff_handoff'] if i==2 else [])
            plan=compile_delta(payload,current,clauses,order,restore(previous,current,order))
            self.assertEqual([n.kind for n in plan.needs],['statement_entry']+(['human'] if i==2 else []))
            previous=dict(complaint_relations=complaint_relations(plan,current))
            self.assertEqual(len(previous['complaint_relations']),1)
            facts,route=product.resolve(plan,order,[],dict(route='direct' if i==1 else 'human'),'chat',None)
            self.assertEqual([f['tool'] for f in facts],['payment_record_scope'])
            self.assertEqual(route['question_reads'][0]['state'],'NOT_ACCESSIBLE')
            self.assertIsNone(route['question_reads'][0]['line'])
            self.assertEqual(route['v4']['tasks'][0]['facts'],[0])
            verdict=product.guard('[1] We charged your card twice.',current,facts,route,'chat','en',order)
            self.assertTrue(verdict.issue)

    def test_handoff_does_not_remove_distinct_support_question(self):
        from src.application.relay_v4_operations import handoff_request
        self.assertFalse(handoff_request('Why did the support agent end my call?'))
        self.assertFalse(handoff_request('Can I have a human agent and where is my refund?'))
        self.assertFalse(handoff_request('不用转人工。'))
        self.assertTrue(handoff_request('怎样联系人工客服？'))

    def test_first_contact_is_not_a_catalogue_question(self):
        text='Can I speak to a human agent?'
        for items in ([],[dict(clause=1,role='question',subject='support',topic='other',
                                 sku='',read='none',tone='neutral')]):
            plan=compile_delta(Changes(items=items,controls=['staff_handoff']),[text],anchors([text])[1],None,[])
            self.assertEqual([(r.kind,r.source,r.event['mentions'][0]['quote']) for r in plan._records],
                             [('inquiry','support',text)])
            self.assertEqual(plan._reads,[])
            self.assertEqual(plan._delta['actions'],['staff_handoff'])
            self.assertEqual(plan.complaint_intent,'no')
