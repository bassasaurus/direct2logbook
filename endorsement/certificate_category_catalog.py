"""Part 61 experience specifications for supported non-airplane categories.

Reviewed against eCFR §§ 61.1, 61.65, 61.109(c)-(h), 61.129(c)-(h),
61.161 and 61.163 on 2026-12-02. Initial certificates, not § 61.63 add-ons.
Sources and conditions are displayed alongside the calculated evidence.
"""
from decimal import Decimal


def hours(label, required, source='selected', field='duration', confirm=False, note='', **filters):
    return dict(label=label, kind='hours', target=Decimal(str(required)), source=source,
                field=field, confirm=confirm, note=note, filters=filters)


def flights(label, required, source='selected', confirm=False, note='', **filters):
    return dict(label=label, kind='flights', target=required, source=source,
                confirm=confirm, note=note, filters=filters)


def operations(label, required, source='selected', full_stop=False, towered=False, **filters):
    return dict(label=label, kind='operations', target=required, source=source, confirm=True,
                full_stop=full_stop, towered=towered, note='Confirm paired takeoffs, landing locations, full stops where required, and traffic-pattern operations. Towered items require the tower to be operating.', filters=filters)


def route(label, required, source='selected', **filters):
    return dict(label=label, kind='route', required=required, source=source, filters=filters,
                confirm=True, note='Distances are great-circle estimates. Confirm actual landing points, route, training purpose, and day/night conditions. Full stops apply only where specified.')


def confirm(label, required, note=''):
    return dict(label=label, kind='confirmation', required=required, confirm=True, note=note)


def prep():
    return hours('Recent practical-test preparation', 3, dual=True, recent=True, confirm=True,
                 note='Verify preparation for the practical test within the preceding two calendar months from the test month. The estimate uses this month.')


def instrument_rows(category_name, distance):
    return [
        hours('PIC cross-country', 50, 'all', pic=True, xc=True),
        hours(f'PIC cross-country in {category_name}', 10, pic=True, xc=True),
        hours('Actual / simulated instrument', 40, 'all', field='instrument_total',
              note='Aircraft instrument time shown. Approved device credit requires separate confirmation; it is not flight time.'),
        hours('Instrument instruction', 15, field='instrument_total', dual=True, confirm=True,
              note='Confirm the instructor held the instrument privileges appropriate to the rating. Approved device instruction may require separate credit.'),
        hours(f'Recent instrument instruction in {category_name}', 3, field='instrument_total', dual=True, recent=True, confirm=True,
              note='Confirm appropriate-aircraft instrument instruction within two calendar months before the practical test.'),
        route('IFR training cross-country', f'{distance} NM routed distance · approach at each airport · 3 approach kinds',
              dual=True, total=distance, approaches=3),
    ]


def rotor_private(helicopter):
    result = [hours('Total flight time', 40, 'all'), hours('Flight training', 20, dual=True),
              hours('Solo flight time', 10, solo=True), hours('Cross-country flight training', 3, dual=True, xc=True),
              hours('Night flight training', 3, dual=True, field='night'),
              route('Night training cross-country', '>50 NM total', dual=True, night=True, total=50, strict_total=True),
              operations('Night training full-stop takeoffs / landings', 10, dual=True, night=True, full_stop=True)]
    if helicopter:
        result.append(hours('Training by reference to instruments', 3, dual=True, field='simulated_instrument', confirm=True,
                            note='Confirm the required instrument-reference maneuvers were covered.'))
    result += [prep(), hours('Solo cross-country', 3, solo=True, xc=True),
               route('Solo long cross-country', '100 NM total · landings at 3 points · one segment >25 NM',
                     solo=True, total=100, stops=3, leg=25, strict_leg=True),
               operations('Solo towered-airport full stops', 3, solo=True, full_stop=True, towered=True)]
    return result


def rotor_commercial(helicopter):
    result = [hours('Total pilot flight time', 150, 'all'), hours('Powered-aircraft time', 100, 'powered'),
              hours('Time in selected class', 50 if helicopter else 25), hours('PIC time', 100, 'all', pic=True),
              hours('PIC time in selected class', 35 if helicopter else 10, pic=True),
              hours('PIC cross-country in selected class', 10 if helicopter else 3, pic=True, xc=True),
              hours('Flight training', 20, dual=True),
              hours('View-limiting instrument training', 5 if helicopter else 2.5, dual=True, field='simulated_instrument', confirm=True,
                    note='Appropriate approved devices can qualify; shown separately from aircraft time. Confirm required maneuvers.'),
              route('Daytime training cross-country', '2 hr day · >50 NM from departure', dual=True, day=True, min_hours=2, furthest=50, strict_furthest=True)]
    if helicopter:
        result.append(route('Nighttime training cross-country', '2 hr night · >50 NM from departure', dual=True, night=True, min_hours=2, furthest=50, strict_furthest=True))
    else:
        result += [hours('Night flight training', 2, dual=True, field='night'),
                   operations('Night training full-stop takeoffs / landings', 10, dual=True, night=True, full_stop=True)]
    result += [prep(), hours('Solo / supervised PIC-duty time', 10, solo=True, confirm=True,
                             note='Solo hours shown. The alternative requires verified PIC duties with an authorized instructor aboard.'),
               route('Solo / PIC-duty long cross-country', 'Landings at 3 points · a segment ≥50 NM from departure',
                     solo=True, stops=3, furthest=50),
               hours('Solo / PIC-duty night VFR', 5, solo=True, field='night', confirm=True,
                     note='Confirm night VFR conditions or the qualifying supervised PIC-duty alternative.'),
               operations('Solo / PIC-duty night takeoffs / landings', 10, solo=True, night=True)]
    return result


def powered_lift_private():
    return [hours('Total flight time', 40, 'all'), hours('Flight training', 20, dual=True),
            hours('Solo flight time', 10, solo=True), hours('Cross-country flight training', 3, dual=True, xc=True),
            hours('Night flight training', 3, dual=True, field='night'),
            route('Night training cross-country', '>100 NM total', dual=True, night=True, total=100, strict_total=True),
            operations('Night training full-stop takeoffs / landings', 10, dual=True, night=True, full_stop=True),
            hours('Training by reference to instruments', 3, dual=True, field='simulated_instrument', confirm=True),
            prep(), hours('Solo cross-country', 5, solo=True, xc=True),
            route('Solo long cross-country', '150 NM total · full stops at 3 points · one segment >50 NM',
                  solo=True, total=150, stops=3, leg=50, strict_leg=True, full_stop=True),
            operations('Solo towered-airport full stops', 3, solo=True, full_stop=True, towered=True)]


def powered_lift_commercial():
    return [hours('Total pilot flight time', 250, 'all'), hours('Powered-aircraft time', 100, 'powered'),
            hours('Powered-lift time', 50), hours('PIC time', 100, 'all', pic=True),
            hours('Powered-lift PIC time', 50, pic=True), hours('PIC cross-country', 50, 'all', pic=True, xc=True),
            hours('Powered-lift PIC cross-country', 10, pic=True, xc=True), hours('Flight training', 20, dual=True),
            hours('View-limiting instrument training', 10, 'all', dual=True, field='simulated_instrument', confirm=True),
            hours('Powered-lift view-limiting instrument training', 5, dual=True, field='simulated_instrument', confirm=True),
            route('Daytime training cross-country', '2 hr day · >100 NM from departure', dual=True, day=True, min_hours=2, furthest=100, strict_furthest=True),
            route('Nighttime training cross-country', '2 hr night · >100 NM from departure', dual=True, night=True, min_hours=2, furthest=100, strict_furthest=True),
            prep(), hours('Solo / supervised PIC-duty time', 10, solo=True, confirm=True,
                          note='Solo hours shown. Confirm any supervised PIC-duty alternative separately.'),
            route('Solo / PIC-duty long cross-country', '300 NM total · 3 landing points · a point ≥250 NM from departure',
                  solo=True, total=300, stops=3, furthest=250),
            hours('Solo / PIC-duty night VFR', 5, solo=True, field='night', confirm=True),
            operations('Solo / PIC-duty night towered takeoffs / landings', 10, solo=True, night=True, towered=True)]


def atp_rows(helicopter=False):
    result = [hours('Total pilot flight time', 1200 if helicopter else 1500, 'all'),
              hours('Cross-country', 500, 'all', xc=True, atp=True), hours('Night flight time', 100, 'all', field='night')]
    if helicopter:
        result += [hours('Helicopter night flight time', 15, field='night'), hours('Helicopter flight time', 200),
                   hours('Helicopter PIC / qualifying PIC-duty time', 75, pic=True, confirm=True,
                         note='Ordinary SIC time is not automatically counted as supervised PIC duties.'),
                   hours('Instrument flight time', 75, 'all', field='instrument_total', note='Approved rotorcraft device credit may count separately; standard device limit 25 hr.'),
                   hours('Instrument time in flight', 50, 'all', field='instrument_total'),
                   hours('Helicopter PIC / PIC-duty instrument time', 25, pic=True, field='instrument_total', confirm=True)]
    else:
        result += [hours('Powered-lift PIC / qualifying PIC-duty time', 250, pic=True, confirm=True),
                   hours('Powered-lift PIC cross-country', 100, pic=True, xc=True, atp=True),
                   hours('Powered-lift PIC night', 25, pic=True, field='night'),
                   hours('Instrument flight time', 75, 'all', field='instrument_total', note='Appropriate approved FFS/FTD instrument credit may count separately; standard device limit 25 hr.')]
    return result


def glider_private(experienced):
    result = ([hours('Heavier-than-air experience', 40, 'heavier'), hours('Glider flight time', 3)] if experienced else
              [hours('Glider flight time', 10), flights('Glider flights', 20)])
    if not experienced:
        result.append(hours('Solo glider time', 2, solo=True))
    result += [flights('Solo glider flights / launches', 10, solo=True, confirm=True,
                      note='Each actual glider flight counts as one launch; confirm the required landings.'),
               flights('Recent practical-test preparation flights', 3, dual=True, recent=True, confirm=True,
                       note='Three instructor-led glider flights preparing for the practical test in the preceding two calendar months from the test month.')]
    return result


def glider_commercial(experienced):
    result = ([hours('Heavier-than-air experience', 200, 'heavier'), flights('Glider PIC flights', 20, pic=True)] if experienced else
              [hours('Glider flight time', 25), flights('Glider PIC flights', 100, pic=True)])
    result += [dict(label='Glider instructor training', kind='hours_or_flights', source='selected', filters={'dual': True},
                    hours=3, flights=10, confirm=True, note='Either 3 hours or 10 instructor-led glider training flights.'),
               flights('Recent practical-test preparation flights', 3, dual=True, recent=True, confirm=True)]
    if not experienced:
        result.append(hours('Solo glider time', 2, solo=True))
    result.append(flights('Solo glider flights', 5 if experienced else 10, solo=True))
    return result


def balloon_private(gas):
    result = [hours('Balloon flight training', 10, dual=True, confirm=True), flights('Balloon training flights', 6, dual=True, confirm=True)]
    if gas:
        result += [flights('Two-hour gas-balloon flights', 2, min_hours=2, confirm=True),
                   flights('Recent practical-test preparation flights', 1, dual=True, recent=True, min_hours=2, confirm=True),
                   confirm('PIC-duty training flights', '1 gas-balloon flight with an authorized instructor'),
                   confirm('Controlled ascent', 'One ascent ≥3,000 ft above the launch site')]
    else:
        result += [flights('Recent practical-test preparation flights', 2, dual=True, recent=True, min_hours=1, confirm=True),
                   flights('Solo balloon flights', 1, solo=True, confirm=True),
                   confirm('Controlled ascent', 'One ascent ≥2,000 ft above the launch site')]
    return result


def balloon_commercial(gas):
    result = [hours('Total pilot flight time', 35, 'all'), hours('Balloon flight time', 20, confirm=True),
              flights('Balloon flights', 10, confirm=True), flights('Balloon PIC flights', 2, pic=True, confirm=True),
              hours('Balloon flight training', 10, dual=True, confirm=True), flights('Balloon training flights', 10, dual=True, confirm=True),
              flights('Recent practical-test preparation flights', 2, dual=True, recent=True, min_hours=2 if gas else 1, confirm=True)]
    result += ([confirm('PIC-duty training flights', '2 gas-balloon flights with an authorized instructor')] if gas else
               [flights('Solo balloon flights', 2, solo=True, confirm=True)])
    result.append(confirm('Controlled ascent', f'One ascent ≥{5000 if gas else 3000:,} ft above the launch site'))
    return result


def airship_private():
    return [hours('Airship flight training', 25, dual=True), hours('Cross-country flight training', 3, dual=True, xc=True),
            hours('Night flight training', 3, dual=True, field='night'),
            route('Night training cross-country', '>25 NM total', dual=True, night=True, total=25, strict_total=True),
            operations('Night training full-stop takeoffs / landings', 5, dual=True, night=True, full_stop=True),
            hours('Training by reference to instruments', 3, dual=True, field='simulated_instrument', confirm=True),
            prep(), hours('PIC-duty training', 5, dual=True, pic=True, confirm=True,
                          note='Logged Dual/PIC time is an estimate; confirm PIC duties with an authorized instructor aboard.')]


def airship_commercial():
    return [hours('Total pilot flight time', 200, 'all'), hours('Airship flight time', 50),
            hours('Airship PIC / PIC-duty time', 30, pic=True, confirm=True),
            hours('Airship PIC / PIC-duty cross-country', 10, pic=True, xc=True, confirm=True),
            hours('Airship PIC / PIC-duty night time', 10, pic=True, field='night', confirm=True),
            hours('Instrument time', 40, 'all', field='instrument_total', confirm=True,
                  note='Aircraft instrument time shown; confirm required instrument training and any approved device time.'),
            hours('Instrument time in flight', 20, 'all', field='instrument_total'),
            hours('Airship instrument time in flight', 10, field='instrument_total'),
            hours('Airship flight training', 20, dual=True), prep(),
            route('Daytime training cross-country', '1 hr day · >25 NM from departure', dual=True, day=True, min_hours=1, furthest=25, strict_furthest=True),
            route('Nighttime training cross-country', '1 hr night · >25 NM from departure', dual=True, night=True, min_hours=1, furthest=25, strict_furthest=True),
            hours('PIC-duty training', 10, dual=True, pic=True, confirm=True),
            route('PIC-duty long cross-country', 'Landings at 3 points · a segment ≥25 NM from departure', dual=True, stops=3, furthest=25),
            hours('PIC-duty night VFR', 5, dual=True, pic=True, field='night', confirm=True),
            operations('PIC-duty night takeoffs / landings', 10, dual=True, pic=True, night=True)]


# Keys retain the Aircraft model's category and class identifiers.
CATEGORY_REQUIREMENTS = {
    ('R', 'HELO', ''): {'private': rotor_private(True), 'instrument': instrument_rows('helicopters', 100), 'commercial': rotor_commercial(True), 'atp': atp_rows(True)},
    ('R', 'GYRO', ''): {'private': rotor_private(False), 'commercial': rotor_commercial(False)},
    ('PL', '', ''): {'private': powered_lift_private(), 'instrument': instrument_rows('powered-lift', 250), 'commercial': powered_lift_commercial(), 'atp': atp_rows()},
    ('GL', '', 'standard'): {'private': glider_private(False), 'commercial': glider_commercial(False)},
    ('GL', '', 'experienced'): {'private': glider_private(True), 'commercial': glider_commercial(True)},
    ('LTA', 'BALLOON', 'heated'): {'private': balloon_private(False), 'commercial': balloon_commercial(False)},
    ('LTA', 'BALLOON', 'gas'): {'private': balloon_private(True), 'commercial': balloon_commercial(True)},
    ('LTA', 'AIRSHIP', ''): {'private': airship_private(), 'commercial': airship_commercial()},
}

SOURCE_PARAGRAPHS = {
    ('R', 'HELO'): ('61.109(c)', '61.129(c)'), ('R', 'GYRO'): ('61.109(d)', '61.129(d)'),
    ('PL', ''): ('61.109(e)', '61.129(e)'), ('GL', ''): ('61.109(f)', '61.129(f)'),
    ('LTA', 'AIRSHIP'): ('61.109(g)', '61.129(g)'), ('LTA', 'BALLOON'): ('61.109(h)', '61.129(h)'),
}
