"""A customer observation has consequences distinct from a choice, a fault or a request."""
import unittest

from src.application import relay_v4_analysis as a
from src.application.relay_v4_contract import read_index
from src.application.relay_intelligence import complaint_relations
from src.application.relay_complaint_management import dashboard, event_projection, scoped_issue


LINE=dict(line_id=2,sku='TEE-7',variant='M',product_id='TEE',name='短袖',category='apparel')
ORDER=dict(id='SAMPLE',line_items=[LINE])
FIT=dict(clause=1,subject='product',role='personal_fit',sku='TEE-7',topic='comfort',read='none',tone='neutral')
ASK=dict(FIT,role='question',topic='other',clause=2,read='stock',target='L')
TEXT='下摆在我身上有点短，打算再看一件。还有 L 码吗？'


def run_plan(turns,items,prior=None,order=ORDER,limits=None):
    raw=a.Changes(items=items,limits=limits or [])
    return a.compile_delta(raw,turns,a.anchors(turns)[1],order,a.restore(prior,turns,order))


def project(turns,plan):
    case=dict(id='Case',order_id=ORDER['id'],channel='chat',status='open',texts=turns,analysis_state='complete')
    links=complaint_relations(plan,turns)
    case['issues']=[event_projection(case,ORDER,scoped_issue(case,ORDER,i)) for i in links]
    return links,dashboard([case])


class PersonalFit(unittest.TestCase):
    def test_different_speakers_do_not_share_the_assertion(self):
        text='My sister says it is loose, but I love the fabric.'
        praise=dict(FIT,role='praise',tone='positive',topic='other',words='I love the fabric')
        context=dict(FIT,role='context',words='My sister says it is loose')
        claim,=run_plan([text],[context,praise])._records
        self.assertEqual(claim.evidence,praise['words'])
        self.assertEqual(claim.event['own_view']['quote'],praise['words'])
        mixed,=run_plan([text],[dict(context,words=text),praise])._records
        self.assertNotIn('own_view',mixed.event)

    def test_relative_target_is_not_a_second_option_query(self):
        turns=['穿起来腰身略窄，还是想试大一号。你们还有L吗？']
        fit=dict(FIT,words='腰身略窄')
        size=dict(FIT,role='question',read='spec',topic='other',target='大一号',words='想试大一号')
        row=run_plan(turns,[fit,size,ASK])
        req,=read_index(row).values()
        self.assertEqual((req[0].field,req[0].target),('stock','L'))
        self.assertEqual(row._records[-1].event['variant_purpose']['quote'],size['words'])
        for clause in ('大一号的腰围是多少？','我想知道大一号的宽度。','大一号的面料呢。','大一号的会合身吗？'):
            msg='穿起来腰身略窄，'+clause+'你们还有L吗？'
            plan=run_plan([msg],[fit,dict(size,words=clause),ASK])
            self.assertEqual(len(read_index(plan)),2)

        other=dict(size,words='想试XL',target='XL')
        self.assertEqual(len(read_index(run_plan([turns[0].replace('大一号','XL')],[fit,other,ASK]))),2)
        self.assertEqual(len(read_index(run_plan(turns,[size,ASK]))),2)

    def test_declined_operation_has_a_shared_vocabulary_with_positive_reads(self):
        from src.application import relay_v4_grounding as g
        for name in ('an exchange','a swap'):
            phrase='For clarity, I do not want '+name+'.'
            msg=phrase+' What size was on the order?'
            p=run_plan([msg],[dict(ASK,read='ordered',target='')])
            self.assertEqual(p._delta['limits'][0]['quote'],phrase)
            self.assertIn(name,g.acknowledge(p._delta,'Size M.','en'))
            self.assertFalse(g.acknowledge(p._delta,'I understand you do not want an exchange.','en'))
            self.assertFalse(g.refusal("If the colour is different, I do not want "+name+"."))
            self.assertFalse(g.refusal("She said, I do not want "+name+"."))

    def test_contract_is_an_order_capability_not_an_utterance_trigger(self):
        for order,allowed in [(dict(line_items=[dict(LINE,category='home')]),False),(ORDER,True),(None,False)]:
            rules,schema=a.analysis_contract(order)
            roles=schema['$defs']['Delta']['properties']['role']['enum']
            self.assertEqual('personal_fit' in roles,allowed)
            self.assertEqual(a.FIT_ROLES in rules,allowed)
            self.assertEqual(roles.count('complaint'),1)

    def test_fit_is_neither_a_defect_nor_an_extra_question(self):
        rows=[dict(FIT,words='下摆在我身上有点短',target='M'),ASK]
        plan=run_plan([TEXT],rows)
        self.assertEqual(plan.complaint_intent,'no')
        self.assertFalse(plan._delta['limits'])
        self.assertEqual([(req.field,req.target) for req,_,_ in read_index(plan).values()],[('stock','L')])
        links,summary=project([TEXT],plan)
        first=links[0]
        self.assertEqual(first['event']['observation'],'preference')
        self.assertEqual(first['event']['target'],'')
        self.assertEqual((first['sentiment'],first['experience']),('neutral','neutral'))
        self.assertEqual(first['evidence'],['下摆在我身上有点短'])
        self.assertFalse(summary.get('quality_signals'))
        self.assertFalse(summary['issues'])
        self.assertEqual(summary['without_active_complaint'],['Case'])
        # Only an explicit change of question establishes the old inquiry as historical.
        next_turn='刚看清，袖口已经开线了。退货的期限是多久？'
        later=run_plan([TEXT,next_turn],[
            dict(FIT,clause=3,role='complaint',topic='damage',words='开线',prior=1),
            dict(ASK,clause=4,subject='after_sales',read='return',target='',words='退货的期限是多久')
        ],dict(complaint_relations=links))
        saved,view=project([TEXT,next_turn],later)
        self.assertEqual(saved[0]['event']['observation'],'preference')
        self.assertEqual(saved[1]['state'],'historical')
        self.assertEqual(saved[-1]['event']['property'],'return')
        self.assertEqual(len(view['issues']),1)
        self.assertEqual(len(view['quality_signals']),1)

    def test_actual_pain_and_rejection_survive_an_option_question(self):
        turns=['袖子勒得我胳膊疼，实在太难受了。还有 L 码吗？']
        row=dict(FIT,role='complaint',words='袖子勒得我胳膊疼',tone='negative',feeling='实在太难受了')
        links,s=project(turns,run_plan(turns,[ASK,row]))
        self.assertEqual((links[1]['kind'],links[1]['sentiment']),('complaint','negative'))
        self.assertEqual(len(s['issues']),1)
        self.assertEqual(len(s['quality_signals']),1)

    def test_different_subjects_and_conflicting_claims_cannot_be_fit(self):
        for override in (dict(subject='support'),dict(read='stock'),dict(topic='damage'),
                         dict(tone='negative'),dict(sku='TEE-8'),dict(change='resolved')):
            with self.subTest(override=override), self.assertRaises(ValueError):
                run_plan([TEXT],[dict(FIT,**override),ASK])
        with self.assertRaises(ValueError):
            run_plan([TEXT],[FIT],order=dict(ORDER,line_items=[dict(LINE,category='home')]))

    def test_same_clause_same_sku_does_not_share_wrong_purpose(self):
        turns=["I'm looking for a larger size. Is L in stock and how wide is M?"]
        other=dict(ASK,read='dimensions',words='how wide is M',target='M')
        want=dict(FIT,role='context',topic='other')
        stock=dict(ASK,words='L in stock')
        for rows in ([want,stock,other],[other,stock,want]):
            plan=run_plan(turns,rows)
            links={i.event['property']:i.event for i in plan._records}
            self.assertIn('variant_purpose',links['stock'])
            self.assertNotIn('variant_purpose',links['dimensions'])
            self.assertEqual(links['dimensions']['target'],'M')
            self.assertEqual(len(read_index(plan)),2)
