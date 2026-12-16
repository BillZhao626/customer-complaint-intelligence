"""Channel and business-scope checks at the public product boundary."""
from unittest import TestCase
from src.application.relay_v4_analysis import Changes, anchors, compile_delta
from src.application.relay_v4_operations import contextual_read
from src.application.relay_v4_context import bind_controls


def ask(**kwargs):
    return dict(dict(clause=1,subject='after_sales',role='question',sku='P1',read='exchange',
                     topic='other',tone='neutral'),**kwargs)


def plan(text,items):
    order=dict(id='local',line_items=[dict(line_id=1,name='手表',sku='P1',product_id='WATCH')])
    raw=Changes(items=items,controls=['exchange_entry'])
    return compile_delta(raw,[text],anchors([text])[1],order,[])


class ScopeTests(TestCase):
    def test_fragment_of_shared_predicate_never_relabels_a_distinct_operation(self):
        for sentence,partial in [('如果退或如果换能有多少天？','退或如果换能有多少天'),
                                 ('Are exchange and return windows identical?', 'return windows')]:
            action='exchange' if 'return' in partial else 'return'
            q=Changes(items=[ask(read=action,words=partial)]).items[0]
            self.assertEqual(contextual_read(q,sentence),action)
        q=Changes(items=[ask(read='return',words='exchange')]).items[0]
        self.assertEqual(contextual_read(q,'How long do I have to exchange it?'),'exchange')

    def test_request_for_information_is_not_an_entry_even_when_extraction_says_it_is(self):
        for text in ['Which photos would you normally ask for?', '想退换的话要拍什么部位？']:
            for read in ('none','exchange','evidence','procedure'):
                result=plan(text,[ask(read=read)])
                self.assertEqual(result._delta['actions'],[])
                self.assertEqual([r.event['property'] for r in result._records],['evidence'])
        result=plan('Please do not ask me to plug it in. What pictures would you need?',
                    [ask(role='complaint',subject='support',sku='',read='none',tone='negative'),ask(clause=2)])
        self.assertEqual([r.kind for r in result._records],['inquiry'])
        self.assertEqual(result._delta['limits'][0]['quote'],'Please do not ask me to plug it in.')

    def test_control_has_a_witness_and_does_not_swallow_a_different_clause(self):
        text='Can you show the confirmation button? What photos should I prepare?'
        result=plan(text,[ask(),ask(clause=2)])
        self.assertEqual(result._delta['actions'],['exchange_entry'])
        self.assertEqual([r.event['property'] for r in result._records],['evidence'])
        for text in ['Do not show the exchange confirmation button.', 'Is an exchange still an option?',
                     '先不要给我换货。','Can I return it instead?']:
            raw=Changes(items=[ask()],controls=['exchange_entry'])
            self.assertFalse(bind_controls(raw,anchors([text])[1],text)[0])

    def test_declining_the_route_revokes_its_copy_and_instructions(self):
        from src.application.relay_v4 import reconcile_controls
        q=plan('What pictures should I take?', [ask()])
        old=dict(route='evidence',intent=dict(service_kind='exchange'),evidence_control='Upload',
                 instruction='start',service_plan=dict(path='evidence',action_scope={'size':'M'},
                 active_action_copy=['evidence_before_exchange','existing_complaint_update_unavailable']))
        result,copy=reconcile_controls(q,old)
        self.assertEqual(result['route'],'direct')
        self.assertIsNone(result['intent'])
        self.assertNotIn('evidence_control',result)
        self.assertNotIn('instruction',result)
        self.assertEqual(copy,['existing_complaint_update_unavailable'])
        self.assertIsNone(result['service_plan']['action_scope'])
        self.assertEqual(result['service_plan']['active_action_copy'],copy)
        self.assertEqual(old['instruction'],'start')

    def test_distinct_read_in_same_sentence(self):
        for message,words in [('Which photos are useful and what is the exchange period?', 'exchange period'),
                              ('换货时需要哪些照片，还有几天能申请换货？','几天能申请换货')]:
            q=plan(message,[ask(read='evidence'),ask(words=words)])
            self.assertEqual([r.event['property'] for r in q._records],['evidence','exchange'])
