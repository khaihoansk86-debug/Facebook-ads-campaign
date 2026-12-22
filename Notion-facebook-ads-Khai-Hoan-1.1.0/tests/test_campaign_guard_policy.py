import unittest
from ads_core.campaign_guard_policy import campaign_guard_decision, GuardPolicyError


class CampaignGuardPolicyTests(unittest.TestCase):
    def setUp(self):
        self.campaign = dict(id='123', account_id='456', created_time='2026-10-17T01:00:00+00:00', status='ACTIVE')
        self.context = dict(account_id='act_456', activated_at='2026-10-17T00:00:00+00:00', exempt_ids=set(), approved_ids=set())

    def decide(self):
        return campaign_guard_decision(self.campaign, **self.context)

    def test_only_new_unapproved_active_campaign_requests_pause(self):
        self.assertEqual(self.decide()['action'], 'PAUSE')
        self.assertEqual(self.campaign['status'], 'ACTIVE')
        self.campaign['status'] = 'PAUSED'
        self.assertEqual(self.decide()['action'], 'WAIT')
        self.campaign['status'] = 'ACTIVE'
        self.assertEqual(self.decide()['action'], 'PAUSE')

    def test_existing_campaign_is_exempt_even_without_creation_date(self):
        self.context['exempt_ids'].add('123')
        del self.campaign['created_time']
        self.assertEqual(self.decide()['action'], 'SKIP')

    def test_old_campaign_not_in_snapshot_is_not_paused(self):
        self.campaign['created_time'] = self.context['activated_at']
        self.assertEqual(self.decide()['reason'], 'CREATED_BEFORE_ACTIVATION')

    def test_approved_campaign_is_not_reactivated_by_scan(self):
        self.context['approved_ids'].add('123')
        self.campaign['status'] = 'PAUSED'
        self.assertEqual(self.decide()['action'], 'SKIP')

    def test_wrong_account_and_missing_time_fail_closed(self):
        self.campaign['account_id'] = '999'
        with self.assertRaises(GuardPolicyError): self.decide()
        self.campaign['account_id'] = '456'
        self.campaign['created_time'] = '2026-10-17'
        with self.assertRaises(GuardPolicyError): self.decide()

    def test_unknown_status_alerts_instead_of_writing(self):
        self.campaign['status'] = 'UNKNOWN'
        self.assertEqual(self.decide()['action'], 'ALERT')
