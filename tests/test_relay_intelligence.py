"""Regression coverage for the scoped checks discovered in the pilot."""

from types import SimpleNamespace
import unittest

from src.application.relay_intelligence import response_path, stop_reason
from src.application.relay_pilot import quality_with_verified_dates


class RelayServiceQualityTest(unittest.TestCase):
    def test_reply_does_not_assume_nonexistent_customer_controls(self):
        self.assertIsNone(response_path({"route":"confirm"},"email")["control"])
        self.assertEqual(response_path({"route":"confirm"},"chat")["control"],"确认并登记核查")
        self.assertEqual(stop_reason("您可以在商品页面按提示操作。",["想问一下退款"],[]),"invented_channel")
        self.assertIsNone(stop_reason("这笔退款还在处理中。",["想问一下退款"],[]))

    def test_only_the_verified_date_in_a_date_context_can_clear_the_channel_gate(self):
        finding=dict(code="unverified_contact_channel",quote="2026-12-08",severity="block")
        old=dict(status="blocked",findings=[finding],human_approved=False)
        candidate=SimpleNamespace(metadata={"relay_pilot":{"service_facts":[
            {"key":"refund","text":"最近更新于 2026-12-08。"}]}})
        past=SimpleNamespace(metadata={})
        valid="退款仍在处理中，最近更新于 2026-12-08。"
        verify=lambda r,text:quality_with_verified_dates(lambda *_:old,r,None,text,True)
        accepted=verify(candidate,valid)
        self.assertEqual(accepted["status"],"review_required")
        self.assertFalse(accepted["human_approved"])
        self.assertEqual(verify(candidate,valid+"请拨打 2026-12-08。"),old)
        self.assertEqual(verify(past,valid),old)


if __name__=="__main__":
    unittest.main()
