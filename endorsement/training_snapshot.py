"""Present only flight metadata preserved inside a verified signed payload."""

def signed_flight_details(payload, *, include_remarks=True):
    if payload.get('document', {}).get('kind') != 'LES':
        return []
    record = payload.get('signing_audit', {}).get('training_record')
    if not record:
        return ['Linked Flight Details: Not Preserved in This Historical Signature.']
    def recorded(value):
        return value is not None and str(value).strip() not in ('', 'None')
    parts = []
    if recorded(record.get('duration')):
        parts.append(str(record['duration']) + ' hr')
    for field in ('aircraft', 'registration', 'device_id', 'route'):
        if recorded(record.get(field)):
            parts.append(str(record[field]))
    lines = ['Linked Flight Details at Signing: ' + ' · '.join(parts)] if parts else []
    if include_remarks and recorded(record.get('remarks')):
        lines.append('Remarks at Signing: ' + str(record['remarks']))
    if include_remarks:
        if recorded(record.get('night_full_stop_count')):
            lines.append('Night Full Stops at Signing: ' + str(record['night_full_stop_count']))
        if str(record.get('intercepting_tracking')).lower() == 'true':
            lines.append('Intercepting / Tracking at Signing: Yes')
        identification = record.get('approach_identification')
        if identification:
            from types import SimpleNamespace
            from flights.approach_locations import approach_label
            lines.append('Approaches at Signing: ' + ' · '.join(
                f'{approach_label(SimpleNamespace(**item))} × {item["number"]}' for item in identification))
        approaches = record.get('approaches') or []
        if approaches and not identification:
            lines.append('Approaches at Signing: ' + ' · '.join(
                f'{kind} × {count}' for kind, count in approaches))
    return lines
