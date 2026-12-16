"""Control evidence comes from the same option, never from a false eligibility flag or a chat utterance."""
from copy import deepcopy
from unittest import TestCase
from src.application import relay_v4_bindings as binding, relay_v4_terms as terms
from src.application.relay_v4_scope import limit_record, review_scope
from src.application.relay_v4_contract import exchange_sources


class ExchangeScope(TestCase):
    def setUp(self):
        self.order=dict(id='Local')
        self.line=dict(line_id=3,sku='x',variant='S')
        self.row=dict(order_id='Local',line_id=3,target_sku='blue',variant='XL',stock=3,price_cents=88,
                      target_price=88,same_price=True,submittable=True,terms_id='Q')

    def control(self,target='XL',**changes):
        data,basis=binding.exchange_quote(self.order,self.line,target,{**self.row,**changes})
        value='exchange_confirmation_available' if data['submittable'] else 'exchange_confirmation_unavailable'
        control=dict(value=value,tool='service_capability',line_id=3,order_id='Local')
        terms.scope_control(control,basis)
        return data,control

    def test_absent_option_and_original_size_do_not_assert_price_inequality(self):
        for size in ['2XL','S']:
            row,f=self.control(size,target_sku=None,target_price=None,stock=None,variant=None,same_price=False)
            self.assertIsNone(row['same_price'])
            self.assertFalse(row['submittable'])
            self.assertNotIn('单价不同',f['text'])
            self.assertNotIn('differs',f['text_en'])
            self.assertIn('already' if size=='S' else 'do not list',f['text_en'])

    def test_missing_price_mismatched_variant_or_unrelated_line_never_grant(self):
        for changes in [dict(target_price=None),dict(price_cents=None),dict(same_price=False)]:
            row,record=self.control(**changes)
            self.assertIsNone(row['same_price'])
            self.assertFalse(row['submittable'])
            self.assertIn('unconfirmed',record['text_en'])
            self.assertEqual(binding.price(self.order,self.line,'XL',{**self.row,**changes}),([],'UNKNOWN'))

        for changes in [dict(variant='M'),dict(line_id=4),dict(order_id='Other')]:
            with self.assertRaises(ValueError):
                self.control(**changes)

    def test_real_price_difference_stock_and_unrelated_hold_are_distinct(self):
        for changes,word in [(dict(same_price=False,target_price=94),'differs'),(dict(stock=0),'out of stock')]:
            _,control=self.control(**changes,submittable=False)
            self.assertIn(word,control['text_en'])
        _,control=self.control(submittable=False)
        self.assertNotIn('text_en',control)

    def trace(self):
        texts=['Some stock?', 'Where would I review that?']
        _,record=self.control()
        intent=dict(service_kind='exchange',line_id=3,size='XL',reservation_offer='XL')
        decision=dict(route='confirm',bound_order='Local',intent=intent,
            v4=dict(texts=texts,turn=2,actions=['exchange_entry'],limits=[],tasks=[]),
            service_plan=dict(active_action_copy=[record['value']],action_scope=dict(intent)))
        decision['read_boundary']=dict(non_executing=True,exchange=exchange_sources(decision,[record],'Local'))
        return dict(profile='relay-v4',object='Local',decision=decision,service_facts=[record])

    def test_control_is_neither_customer_prohibition_nor_consent(self):
        tr=self.trace()
        t=tr['decision']['v4']['texts']
        states=[limit_record(tr)]
        result=review_scope(states,t)
        self.assertEqual(result['turn_limits'],[])
        self.assertEqual(result['exchange_context'][0]['quote'],t[-1])
        self.assertEqual(result['exchange_context'][0]['reads'][0]['kind'],'entry')
        self.assertFalse(review_scope(states,t,visible=t[0])['exchange_context'])
        self.assertFalse(review_scope(states,['Other',t[1]])['exchange_context'])
        self.assertFalse(limit_record(dict(tr,suppressed=True)))
        for field in ['size','reservation_offer','line_id']:
            bad=deepcopy(tr)
            bad['decision']['intent'][field]='unrelated'
            self.assertFalse(limit_record(bad))
        self.assertFalse(limit_record(dict(tr,object='unrelated')))
        tr['service_facts'][0]['text']='tampered'
        self.assertFalse(limit_record(tr))

    def test_stock_read_is_bound_to_requested_fields_and_variant(self):
        fact=dict(order_id='Local',line_id=3,tool='check_exchange_inventory',variant='XL',quantity=0)
        request=dict(property='stock',line=3,target='XL',facts=[0])
        decision=dict(bound_order='Local',question_reads=[request])
        self.assertEqual(exchange_sources(decision,[fact],'Local')[0]['kind'],'stock')
        for change in [dict(order_id='other'),dict(line_id=1),dict(variant='L')]:
            self.assertFalse(exchange_sources(decision,[dict(fact,**change)],'Local'))
        request['facts']=[]
        self.assertFalse(exchange_sources(decision,[fact],'Local'))

    def test_conditional_procedure_and_policy_are_different(self):
        from src.application.relay_v4_analysis import Changes, anchors
        from src.application.relay_v4_context import controls
        def check(q,words,topic='procedure'):
            raw=Changes(items=[dict(clause=1,role='question',subject='after_sales',sku='x',
                topic=topic,read='exchange',target='XL',tone='neutral',words=words)],
                controls=['exchange_entry'],target='XL')
            self.assertEqual(raw.items[0].topic,'comfort' if topic=='comfort' else 'other')
            self.assertNotIn('read_hint',raw.items[0].model_dump())
            self.assertNotIn('read_hint',Changes.model_json_schema()['$defs']['Delta']['properties'])
            return controls(raw,anchors([q])[1],q)
        self.assertEqual(check('假如最后选了 XL，该从哪里开始操作？','从哪里开始操作'),{'exchange_entry'})
        self.assertEqual(check('If I decide on XL, where would I start?', 'where would I start'),{'exchange_entry'})
        self.assertFalse(check('如果换 XL 要几天？','几天'))
        self.assertFalse(check('What if I wanted XL instead?','wanted XL','other'))
        self.assertFalse(check('如果选 XL 呢？','unrelated'))
        for topic in ('procedure','other','comfort','exchange'):
            for words in ('哪里开始办理','怎么操作'):
                self.assertEqual(check('要是选 XL，'+words+'？',words,topic),{'exchange_entry'})
            self.assertEqual(check('If we decide on XL, where do we click?', 'where do we click',topic),
                             {'exchange_entry'})
            self.assertFalse(check('What if I wanted XL instead?', 'wanted XL',topic))
            self.assertFalse(check('如果选 XL，怎么确认差价？','怎么确认差价',topic))
            self.assertFalse(check('要是选 L，去哪里确认？','哪里确认',topic))
            self.assertFalse(check('如果选 XL，哪件衣服才合适？','哪件衣服才合适',topic))
            self.assertFalse(check('如果要 XL 或 S 怎么操作？','怎么操作',topic))
            self.assertFalse(check('如果选 XL，去哪里确认？','我会操作',topic))

    def test_unsubstantiated_navigation_is_not_a_policy_answer(self):
        from src.application.relay_v4 import guard
        def verdict(text):
            return guard(text,['What options are there?'],[],dict(route='direct'),'chat','en').issue
        for advice in ['打开订单页，再选退货提交。','退款按钮就在应用首页。','Select the exchange button and press Submit.',
                       'Go to the order details page and open the return form.']:
            self.assertTrue(verdict(advice))
        for caveat in ['您可以请店员核对当前渠道的库存。','请勿点击换货申请。','Do not open the exchange form.',
                       'Please check the paper guide for illustrations.']:
            self.assertFalse(verdict(caveat))

    def test_material_control_cannot_grant_submission_of_a_case(self):
        from src.application.relay_v4_authority import unverified_navigation
        evidence=dict(route='evidence')
        for line in ['Use the upload control to submit a photo.', '点击这里提交图片。']:
            self.assertFalse(unverified_navigation(line,evidence))
            self.assertTrue(unverified_navigation(line,dict(route='direct')))
        for line in ['Use the order page to submit photos.', '点击这里提交申请。', 'Open the exchange form.']:
            self.assertTrue(unverified_navigation(line,evidence))

    def test_option_refinement_requires_a_matching_explicit_target(self):
        from src.application.relay_v4_analysis import Changes,anchors
        from src.application.relay_v4_context import variant_intent
        base=dict(role='question',subject='product',sku='x',tone='neutral',topic='other',target='L')
        a,b=Changes(items=[dict(base,clause=1,words='a larger size',read='spec'),
                           dict(base,clause=2,words='L in stock',read='stock')]).items
        for first,expected in [('This is tight, I need a larger size.',2),('What is a larger size?',None)]:
            spans=anchors([first+' Is L in stock?'])[1]
            self.assertEqual(variant_intent(a,[a,b],spans),expected)
            self.assertIsNone(variant_intent(a,[a,b.model_copy(update=dict(target='XL'))],spans))
