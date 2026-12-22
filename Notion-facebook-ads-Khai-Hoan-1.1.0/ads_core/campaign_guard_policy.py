"""Pure campaign quarantine policy; no API calls or runtime activation.

The worker must persist its baseline before writes and verify Meta after writes.
This policy deliberately cannot grant approval or change a campaign's status.
"""
from datetime import datetime


class GuardPolicyError(ValueError):
    pass


def _time(value):
    try:
        result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if result.tzinfo is None:
            raise ValueError()
        return result
    except (ValueError, TypeError):
        raise GuardPolicyError('Thiếu thời gian có múi giờ; chưa được phép xử lý Campaign.') from None


def campaign_guard_decision(campaign, *, account_id, activated_at, exempt_ids, approved_ids):
    """Return SKIP/PAUSE/WAIT/ALERT without mutating inputs or trusting names.

    exempt_ids must come from a completely paginated activation snapshot.
    approved_ids must come from durable, authenticated admin decisions, not UI input.
    Missing or mismatched identity never authorizes a Meta write.
    """
    expected = str(account_id).removeprefix('act_')
    actual = str(campaign.get('account_id') or '').removeprefix('act_')
    campaign_id = str(campaign.get('id') or '')
    if not expected.isdecimal() or not campaign_id.isdecimal() or actual != expected:
        raise GuardPolicyError('Campaign thiếu định danh hoặc không thuộc tài khoản được bảo vệ.')
    if campaign_id in exempt_ids:
        return {'action': 'SKIP', 'reason': 'EXEMPT_EXISTING'}
    if _time(campaign.get('created_time')) <= _time(activated_at):
        return {'action': 'SKIP', 'reason': 'CREATED_BEFORE_ACTIVATION'}
    if campaign_id in approved_ids:
        return {'action': 'SKIP', 'reason': 'ADMIN_APPROVED'}
    status = campaign.get('status')
    if status == 'ACTIVE':
        return {'action': 'PAUSE', 'reason': 'NEW_UNAPPROVED'}
    if status == 'PAUSED':
        return {'action': 'WAIT', 'reason': 'AWAITING_ADMIN'}
    if status in {'ARCHIVED', 'DELETED'}:
        return {'action': 'SKIP', 'reason': 'NOT_RUNNABLE'}
    return {'action': 'ALERT', 'reason': 'UNKNOWN_STATUS'}
