"""Render staff intent from the same verified turns and events as the management view."""
_KIND = {'complaint':'投诉', 'inquiry':'咨询', 'praise':'好评', 'negative_experience':'体验问题'}
_STATE = {'resolved':'已解决', 'corrected':'已更正', 'historical':'历史'}
_INCOMPLETE = '分析不完整，请核对客户原文。'


def _quote(span, texts, subject, quote):
    start, end = span.get('start'), span.get('end')
    if not isinstance(start,int) or not isinstance(end,int) or not 0 <= start < end:
        return ''
    if span.get('source') == 'subject':
        text = subject
    else:
        turn = span.get('turn')
        if not isinstance(turn,int) or not 1 <= turn <= len(texts):
            return ''
        text = texts[turn - 1]
    if not text or end > len(text) or text[start:end] != quote:
        return ''
    return quote.strip()


def staff_summary(trace, turns, subject):
    """No new intent detection and no write to the underlying issue/request arrays."""
    rows = trace.get('complaint_relations') or []
    if trace.get('analysis_issue') or not rows:
        return _INCOMPLETE
    parts = []
    for row in rows:
        quote = _quote(row, turns, subject, (row.get('evidence') or [''])[0])
        if not quote:
            return _INCOMPLETE
        kind = _KIND.get(row.get('kind'), '反馈')
        name = (row.get('name') or '').strip()
        label = kind if not name or name in quote else f'{kind} · {name}'
        state = row.get('state')
        if state != 'current':
            label += '（' + _STATE.get(state, '状态待核对') + '）'
        parts.append(f'{label}「{quote}」')
    scope = (trace.get('decision') or {}).get('v4') or {}
    for limit in scope.get('limits', []):
        quote = _quote(limit, turns, subject, limit.get('quote'))
        if not quote:
            return _INCOMPLETE
        origin = '主题限制' if limit.get('source') == 'subject' else '客户限制'
        if limit in scope.get('product_preferences',[]):
            origin = '客户偏好'
        parts.append(f'{origin}「{quote}」')
    return '  '.join(parts)
