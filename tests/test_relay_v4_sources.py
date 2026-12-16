"""A listing and the contents of a physical document have different provenance."""
import json
import unittest

from src.application import relay_v4 as app, relay_v4_grounding as evidence


class SourceAccess(unittest.TestCase):
    listing=dict(tool='get_product',field='description',value='verified',text='含安装说明，外壳可用软布清洁。',line_id=3)

    def test_documents_are_not_the_listing(self):
        for s in ['The guide clearly recommends a cloth.', 'According to the care tag, rinse in water.',
                  'The label for this item says to wipe.', '洗标上建议手洗。', '根据随附说明书，可用软布。',
                  'The sticker does not mention the size.', '说明书里并没有写明。']:
            with self.subTest(s=s):
                self.assertTrue(evidence.unread_document(s,[self.listing,dict(line_id=7,record_kind='manual_text')]))

    def test_checking_is_not_asserting(self):
        for s in ['The product description recommends wiping with a soft cloth.',
                  'The instructions are included.', 'Check what the label says before washing.',
                  'I cannot confirm whether the manual lists a size.', '可以核对一下洗标上写着什么。',
                  '您可以查看成分标签。', '请勿强行拆下吊牌。', '商品说明里列出了材质。']:
            with self.subTest(s=s):
                self.assertFalse(evidence.unread_document(s,[self.listing]))

    def test_generic_description_or_included_guide(self):
        description='便携包的说明里建议用软布清洗。'
        self.assertFalse(evidence.unread_document(description,[dict(tool='get_product',text='建议用软布清洗。')]))
        self.assertTrue(evidence.unread_document('内附使用手册，说明里建议用软布清洗。',[self.listing]))
        self.assertTrue(evidence.unread_document('说明书里建议用软布清洗。',[self.listing]))

    def test_one_scope_for_storage_and_generation(self):
        texts=['My instructions are damaged. Is that on the tag?']
        scope=evidence.source_limit([self.listing],texts[0])
        self.assertEqual(scope,dict(source='product description',unread_documents=['label','manual']))
        self.assertIsNone(evidence.source_limit([self.listing],'What material is it?'))
        self.assertIsNone(evidence.source_limit([dict(tool='get_order')],texts[0]))
        task=dict(id=1,task='q',field='spec',kind='inquiry',words='Is that',facts=[0],source_access=scope)
        route=dict(v4=dict(tasks=[task],texts=texts,actions=[],limits=[]))
        data=json.loads(app.messages([self.listing],route,'en','email',[],None)[1][1])
        self.assertEqual(data['tasks'][0]['source_access'],scope)
        self.assertEqual(data['facts']['0']['line_id'],3)
        self.assertEqual(data['facts']['0']['text'],self.listing['text'])
        route['v4']['response_units']=[dict(ids=[1],purpose='answer',facts=[0])]
        part,=app.contract.writer_units(route['v4'],data['facts'])
        self.assertEqual(part['requests'][0]['source_access'],scope)
