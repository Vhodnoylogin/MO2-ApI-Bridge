"""JSON files and wire formats shared by Bridge, independent of MO2 and Qt."""
import hashlib
import json


def read_object(path, error='a JSON object was expected'):
    with open(path, encoding='utf-8-sig') as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError(error)
    return data


def compact(value, *, sort_keys=False, allow_nan=True):
    return json.dumps(value, ensure_ascii=False, sort_keys=sort_keys,
                      allow_nan=allow_nan, separators=(',', ':')).encode('utf-8')


def fingerprint(value):
    """The existing receipt and idempotency digest uses sorted object keys."""
    return hashlib.sha256(compact(value, sort_keys=True)).hexdigest()
