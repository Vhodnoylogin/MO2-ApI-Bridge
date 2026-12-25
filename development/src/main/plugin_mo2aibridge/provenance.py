# -*- coding: utf-8 -*-
"""Pure assessment of historical installation evidence; no IO or organizer access."""
import json
import math
import ntpath


def _invalid_number(value):
    raise ValueError('nonfinite receipt number')


def _finite_float(value):
    number = float(value)
    return number if math.isfinite(number) else _invalid_number(value)


def decode_provenance(raw):
    """Decode historical JSON without introducing non-JSON floating values.

    Reject both Python's NaN/Infinity extensions and exponent overflow. The
    caller retains the original raw native value when assessment is malformed.
    """
    return json.loads(raw, parse_constant=_invalid_number, parse_float=_finite_float)


def native_id(value, *, allow_zero=False):
    """Nexus mod/file IDs are positive. Legacy mod metadata also uses zero."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        number = int(value)
    except ValueError:
        return None
    return number if number > 0 or (allow_zero and number == 0) else None


def provenance_status(record, current, installed_files=None, metadata_error=None, limit=200):
    """Compare historical metadata only, without certifying the installed selection/bytes.

    Schema 1 receipts predating nativeMetadata cannot prove a current binding. Their
    archive name can still contradict the current native association after Replace.
    No manifest walk, archive access, payload read, hashing or write belongs here.
    """
    status = {'state': 'unknown', 'scope': 'native-metadata',
              'archiveHashVerified': False, 'payloadHashesVerified': False,
              'checks': [], 'reasons': []}
    if record is None:
        status.update(state='absent')
        return status
    if not isinstance(record, dict):
        status.update(state='malformed', reasons=['record-not-object'])
        return status
    if type(record.get('schemaVersion')) is not int or record['schemaVersion'] != 1:
        status['reasons'].append('unsupported-schema')
        return status

    def archive_name(value):
        return ntpath.basename(value).casefold() if isinstance(value, str) and value else None

    def text(value):
        return value if isinstance(value, str) and value else None

    def pairs(value):
        if not isinstance(value, list) or len(value) > max(0, limit):
            return None
        result = []
        for row in value:
            if not isinstance(row, dict):
                return None
            mod_id, file_id = native_id(row.get('modId')), native_id(row.get('fileId'))
            if mod_id is None or file_id is None:
                return None
            result.append((mod_id, file_id))
        return sorted(result)

    def check(field, recorded, actual, normalize):
        before, now = normalize(recorded), normalize(actual)
        state = ('unknown' if before is None or now is None else
                 'match' if before == now else 'mismatch')
        status['checks'].append({'field': field, 'state': state,
                                 'recorded': recorded, 'current': actual})

    check('archive', record.get('archive'), current.get('installationFile'), archive_name)
    snapshot = record.get('nativeMetadata')
    if not isinstance(snapshot, dict):
        status['reasons'].append('missing-native-metadata')
    else:
        for field, normalize in (('installationFile', archive_name), ('version', text),
                                  ('nexusId', lambda value: native_id(value, allow_zero=True)), ('gameName', text)):
            check(field, snapshot.get(field), current.get(field), normalize)
        recorded_files = snapshot.get('installedFiles')
        recorded_pairs, current_pairs = pairs(recorded_files), pairs(installed_files)
        if recorded_pairs is None or current_pairs is None:
            # Keep reply evidence bounded even for an oversized or malformed receipt.
            status['checks'].append({'field': 'installedFiles', 'state': 'unknown'})
            status['reasons'].append(metadata_error or 'installed-files-unavailable')
        else:
            status['checks'].append(dict(field='installedFiles', recorded=recorded_files, current=installed_files,
                                         state='match' if recorded_pairs == current_pairs else 'mismatch'))
    states = [row['state'] for row in status['checks']]
    if 'mismatch' in states:
        status['state'] = 'stale'
    elif not status['reasons'] and states and 'unknown' not in states:
        status['state'] = 'metadata-match'
    elif not status['reasons']:
        status['reasons'].append('metadata-incomplete')
    return status
