"""Small in-memory controls. No live model, account or system state."""
from copy import deepcopy
from unittest import TestCase
from src.application import relay_v4_contract as contract, relay_v4_terms as terms
from src.application.relay_v4_scope import title_restriction
from src.application.relay_v4_analysis import Changes, compile_delta, anchors, restore
from src.application.relay_intelligence import complaint_relations


def compile_rows(turns, changes, previous=None):
    order=dict(id='fixture',line_items=[
        dict(line_id=1,name='水杯',sku='P-1',product_id='MUG'),
        dict(line_id=2,name='布袋',sku='B-1',product_id='BAG')])
    defaults=dict(role='question',sku='B-1',subject='product',topic='other',tone='neutral',read='spec')
    raw=Changes(items=[dict(defaults,**item) for item in changes])
    plan=compile_delta(raw,turns,anchors(turns)[1],order,restore(previous,turns,order))
    return dict(complaint_relations=complaint_relations(plan,turns))


class ScopedFacts(TestCase):
    def test_both_actions_use_the_same_bound_subject(self):
        turns=['Which version of the bag did I order?']
        before=compile_rows(turns,[dict(clause=1,read='ordered')])
        follow=['Are exchange and return time limits identical? How long do I have?']
        args=[dict(subject='after_sales',clause=i,read='exchange') for i in (2,3)]
        rows=compile_rows(turns+follow,args,before)['complaint_relations']
        self.assertEqual([r['event']['property'] for r in rows],['ordered','exchange','return'])
        self.assertEqual([r['event']['line_id'] for r in rows],[2,2,2])
        self.assertEqual(rows[0]['state'],'historical')
        self.assertNotEqual(rows[-1]['event']['concern_id'],rows[-2]['event']['concern_id'])
        for r in rows[-2:]:
            self.assertIn('How long do I have?',r['event']['mentions'][-1]['quote'])
        ambiguous=compile_rows(follow,[dict(args[0],clause=1)])['complaint_relations']
        self.assertEqual(len(ambiguous),1)
        negative=compile_rows(turns+['How long for an exchange, not a return?'],[args[0]],before)
        self.assertEqual(len(negative['complaint_relations']),2)

    def test_equality_and_inequality_have_the_same_proof_obligation(self):
        def proof(a,b):
            tasks,reads,facts=[],[],[]
            for j,(action,days) in enumerate(zip(('exchange','return'),(a,b))):
                t=dict(id=j+1, task=action,change='none',kind='inquiry',target='',field=action,
                       facts=[j], window=dict(basis='delivery',days=days,action=action))
                tasks.append(t)
                reads.append(dict(concern_id=action,line=3,sku='L',property=action,state='FOUND',facts=[j]))
                facts.append(dict(tool='check_policy',value='within_window',order_id='T',line_id=3,
                    policy_action=action,policy_id='PA',as_of='2026-12-01',policy_days=days,window_basis='delivery'))
            return tasks,facts,reads
        same,diff=proof(8,8),proof(8,45)
        for s in ['The deadlines are the same.', '时限一样。']:
            self.assertFalse(terms.unsupported_comparison(s,*same))
            self.assertTrue(terms.unsupported_comparison(s,*diff))
        for s in ['The windows are different.', 'The periods are not identical.', '期限不同。']:
            self.assertTrue(terms.unsupported_comparison(s,*same))
            self.assertFalse(terms.unsupported_comparison(s,*diff))
        msg='The windows are equal.'
        self.assertTrue(terms.unsupported_comparison(msg,*(x[:1] for x in same)))
        for key,value in [('order_id','Q'),('line_id',0),('as_of','tomorrow'),('policy_action','exchange')]:
            bad=deepcopy(same)
            bad[1][1][key]=value
            self.assertTrue(terms.unsupported_comparison(msg,*bad))
        self.assertFalse(terms.unsupported_comparison("I can't say whether the periods are equal.",*diff))

    def test_preference_never_certifies_an_attribute(self):
        q='How thick is the one I bought'
        t=dict(kind='inquiry',id=1,field='spec',task='J',state='RECORD_READ',change='none',facts=[0])
        p=dict(turn=1,quote='I like the light one.')
        state=dict(tasks=[t],actions=[],texts=[q+'? '+p['quote']],limits=[p],product_preferences=[p])
        reads=[dict(property='spec',line=4,sku='L',question=q,concern_id='J',state=t['state'],facts=[0])]
        f=[dict(tool='get_order',value='verified',sku='L',ordered_variant='7mm',order_id='K',line_id=4)]
        order=dict(id='K',line_items=[dict(line_id=4,sku='L',variant='7mm')])
        route=dict(v4=state,question_reads=reads,route='direct',bound_order='K')
        def render():
            return contract.quantity_reply(route,f,'en',order)
        state['purchased_quantity']=contract.purchased_quantity(state,reads,f)
        self.assertIn('7mm',render())
        self.assertNotIn('light',render())
        state.update(limits=[],product_preferences=[])
        self.assertIn('7mm',render())
        state['limits']=[dict(quote='Please do not call.')]
        self.assertIsNone(render())
        state['limits']=[]
        state['actions']=['staff_handoff']
        self.assertIsNone(render())
        state['actions']=[]
        f[0]['ordered_variant']='9mm'
        self.assertIsNone(render())
        f[0]['ordered_variant']='7ml'
        self.assertIsNone(contract.purchased_quantity(state,reads,f))

    def test_count_unit_qualifies_loss_without_erasing_independent_objects(self):
        def run(unit):
            return compile_rows([f'I have only two straps. One {unit} is missing.'],
                    [dict(clause=1,role='observation'),dict(clause=2,role='complaint')])['complaint_relations']
        linked=run('strap')
        self.assertEqual(len(linked),1)
        self.assertEqual(len(linked[0]['event']['mentions']),2)
        self.assertEqual(len(run('buckle')),2)

    def test_site_lead_excludes_a_neighbouring_receipt(self):
        def run(text):
            one=dict(subject='store',sku='',read='none',role='context',clause=1)
            issue=dict(one,role='complaint',clause=2)
            row,=compile_rows([text+' Staff ignored my question.'],[one,issue])['complaint_relations']
            return row['evidence'][0]
        self.assertIn('North Station',run('My complaint concerns North Station.'))
        self.assertNotIn('North Station',run('The receipt says North Station.'))
        self.assertNotIn('North Station',run('My complaint is not about North Station.'))

    def test_title_restrictions_never_authorize(self):
        check=lambda h,b: title_restriction(h,b,[],'K-4')
        self.assertEqual(check('K-4 不用补寄','是什么材质？')['quote'],'不用补寄')
        self.assertIsNone(check('K-4 不用补寄','改主意了，请补发。'))
        self.assertIsNone(check('K-1 不用补寄','先等等。'))
