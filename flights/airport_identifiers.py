"""Typed airport identifiers stored on the MapData record itself."""
from django.core.exceptions import ValidationError

ROUTABLE_CODE_KINDS = ('icao', 'iata', 'faa', 'legacy')


def validate_identifiers(value):
    if not isinstance(value, dict):
        raise ValidationError('Use an object mapping code types to lists of identifiers.')
    for kind, codes in value.items():
        if not isinstance(kind, str) or not 1 <= len(kind) <= 10:
            raise ValidationError('Code types must contain 1–10 characters.')
        if not isinstance(codes, list) or any(not isinstance(code, str) or not 1 <= len(code) <= 12 for code in codes):
            raise ValidationError('Each code type needs a list of identifiers containing 1–12 characters.')
        if len(codes) != len(set(codes)):
            raise ValidationError('Remove repeated identifiers within each code type.')


def identifier_pairs(identifiers):
    return {(code, kind) for kind, codes in identifiers.items() for code in codes}


def pack_identifiers(pairs):
    grouped = {}
    for code, kind in pairs:
        grouped.setdefault(kind, set()).add(code)
    return {kind: sorted(codes) for kind, codes in sorted(grouped.items())}
