"""Match the downloaded FAA catalog, with reviewed registry naming aliases.

No designators live in Python constants: the complete FAA catalog is the sole
source of codes. Aliases only reconcile FAA registry and order model names.
Unknown or ambiguous manufacturer/model pairs remain unclassified.
"""
import re
import unicodedata
from collections import defaultdict


def normalized(value):
    value = unicodedata.normalize('NFKD', value).encode('ascii', 'ignore').decode()
    return re.sub(r'[^A-Z0-9]', '', value.upper())


def manufacturer_key(value):
    words = re.sub(r'[^A-Z0-9 ]', ' ', value.upper()).split()
    while words and words[-1] in {'INC', 'CORP', 'CORPORATION', 'COMPANY', 'LIMITED', 'LTD', 'PLC'}:
        words.pop()
    key = ''.join(words)
    return {'ROBINSONHELICOPTER': 'ROBINSON', 'CIRRUSDESIGN': 'CIRRUS',
        'CESSNAAIRCRAFT': 'CESSNA', 'BEECHAIRCRAFT': 'BEECH',
        'JETSTREAMAIRCRAFT': 'JETSTREAM'}.get(key, key)


MODEL_ALIASES = {
    **{('CESSNA', normalized('172' + suffix)): '172' for suffix in 'ABCDEFGHIKLMNPQRS'},
    **{(maker, normalized(model)): base for maker in ('GATESLEARJET', 'LEARJET')
       for model, base in [('35A', '35'), ('36A', '36')]},
    ('BRITISHAEROSPACE', 'BAEJETSTREAM3101'): 'BAe-3100 Jetstream 31',
    ('BRITISHAEROSPACE', 'JETSTREAM3101'): 'BAe-3100 Jetstream 31',
    ('BRITISHAEROSPACE', 'BAEJETSTREAM3201'): 'BAe-3200 Jetstream Super 31',
    ('BRITISHAEROSPACE', 'JETSTREAM3201'): 'BAe-3200 Jetstream Super 31',
    **{('BEECH', normalized(model)): '55 Baron'
       for model in ('95-B55', '95-B55 (T42A)', '95-C55', 'D55', 'E55', 'T-42A')},
    **{('BEECH', normalized(model)): '35 Bonanza' for model in ('35', 'V35', 'V35A', 'V35B')},
    ('ROBINSON', 'R44'): 'R-44 Raven',
    ('ROBINSON', 'R44II'): 'R-44 Raven',
    ('CIRRUS', 'SR22T'): 'SR-22',
    ('AIRTRACTOR', 'AT502A'): 'AT-502',
    ('AIRTRACTOR', 'AT502B'): 'AT-502',
}


class CatalogIndex:
    def __init__(self, rows):
        self.matches = defaultdict(set)
        self.model_numbers = defaultdict(set)
        for row in rows:
            for reference in row['references']:
                if reference['manufacturer'] and reference['model']:
                    maker = manufacturer_key(reference['manufacturer'])
                    self.matches[(maker, normalized(reference['model']))].add(row['designator'])
                    # The order often appends a marketing name ("500 Citation")
                    # which the registry omits. A leading model number is usable
                    # only if every occurrence for that manufacturer has one code.
                    number = re.match(r'([A-Za-z0-9./+-]*\d[A-Za-z0-9./+-]*)(?:\s+(\d[A-Za-z0-9./+-]*))?', reference['model'])
                    if number:
                        key = normalized(' '.join(part for part in number.groups() if part))
                        self.model_numbers[(maker, key)].add(row['designator'])

    def resolve(self, manufacturer, model):
        maker, model = manufacturer_key(manufacturer), normalized(model)
        codes = self.matches.get((maker, model), set())
        if not codes:
            alias = MODEL_ALIASES.get((maker, model))
            model = normalized(alias) if alias else model
            codes = self.matches.get((maker, model), set()) or self.model_numbers.get((maker, model), set())
        return next(iter(codes)) if len(codes) == 1 else ''


def load_index():
    from .models import AircraftTypeDesignator
    return CatalogIndex(AircraftTypeDesignator.objects.values('designator', 'references').iterator(chunk_size=500))
