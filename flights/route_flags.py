"""Local country artwork for resolved route airports; never infer from a code prefix."""
from functools import lru_cache
import json
from pathlib import Path
import unicodedata

from flights.airport_resolution import flight_resolution


def _key(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value).casefold() if c.isalnum())


@lru_cache(maxsize=1)
def _country_codes():
    catalog = Path(__file__).resolve().parent.parent / 'static/images/flags/countries.json'
    countries = json.loads(catalog.read_text())
    codes = {_key(name): code for code, name in countries.items()}
    codes.update({code: code for code in countries})
    aliases = {
        'United States': 'us', 'USA': 'us', 'UK': 'gb',
        'Congo (Kinshasa)': 'cd', 'Congo (Brazzaville)': 'cg',
        'Czech Republic': 'cz', 'Brunei': 'bn', 'Palestinian Territory': 'ps',
        'Palestine': 'ps', 'Swaziland': 'sz', 'East Timor': 'tl',
        'Cape Verde': 'cv', 'Ivory Coast': 'ci', 'Turkey': 'tr',
    }
    codes.update({_key(name): code for name, code in aliases.items()})
    return codes


def flight_route_flags(flight):
    codes = _country_codes()
    route = []
    for item in flight_resolution(flight):
        airport = item['airport']
        country = airport.country.strip() if airport is not None else ''
        code = codes.get(_key(country))
        # Legacy FAA rows store the sovereign country and the territory in state.
        # Preserve that source data while displaying the territory's own artwork.
        if code == 'us' and airport is not None:
            territories = {'PR': ('pr', 'Puerto Rico'), 'GU': ('gu', 'Guam'),
                           'VI': ('vi', 'U.S. Virgin Islands'),
                           'AS': ('as', 'American Samoa'),
                           'MP': ('mp', 'Northern Mariana Islands'),
                           'UM': ('um', 'U.S. Minor Outlying Islands')}
            code, country = territories.get(airport.state.strip().upper(), (code, country))
        route.append({'code': item['code'], 'country': country,
                      'flag': f'images/flags/{code}.svg' if code else ''})
    if route and route[0]['flag'] and all(stop['flag'] == route[0]['flag'] for stop in route):
        for stop in route[1:]:
            stop['flag'] = ''
    return route
