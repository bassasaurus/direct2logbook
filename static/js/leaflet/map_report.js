// Draw on a 1000-unit grid without cropping the captured map or its attribution.
(function (root) {
  'use strict';

  function distance(nm, unit) {
    const [factor, label] = {mi: [1.852 / 1.609344, 'mi'], km: [1.852, 'km']}[unit] || [1, 'NM'];
    return [nm == null ? '—' : number(nm * factor, 1), label];
  }

  function number(value, digits = 0) {
    return value.toLocaleString('en-US', {minimumFractionDigits: digits, maximumFractionDigits: digits});
  }

  function report(map, stats, mileage, unit, dark, range, icon) {
    const output = map.ownerDocument.createElement('canvas');
    const scale = map.width / 1000;
    const top = Math.round(200 * scale);
    const missing = mileage.unavailable > 0;
    output.width = map.width;
    output.height = top + map.height + Math.round((missing ? 270 : 238) * scale);
    const ctx = output.getContext('2d');
    const navy = '#0b2139', mint = '#62ead2', white = '#ffffff', mist = '#b6cddd';
    const ink = dark ? white : navy, muted = dark ? mist : '#485f73';
    const accent = dark ? mint : '#00796e', line = dark ? '#355068' : '#d1dfe7';
    const fleetBlues = dark ? ['#539cff', '#afd7ff', '#2965be'] : ['#164c91', '#62adff', '#2c78d6'];
    ctx.fillStyle = navy;
    ctx.fillRect(0, 0, output.width, output.height);
    ctx.drawImage(map, 0, top);
    ctx.scale(scale, scale);
    ctx.textBaseline = 'middle';

    function text(value, x, y, size, color, width, weight = 600, align = 'left') {
      ctx.textAlign = align;
      ctx.fillStyle = color;
      ctx.font = weight + ' ' + size + 'px system-ui, sans-serif';
      ctx.fillText(value, x, y, width);
    }
    function rect(x, y, width, height, color) {
      ctx.fillStyle = color;
      ctx.fillRect(x, y, width, height);
    }
    function headline(value, suffix, caption, x, width) {
      text(value, x, 111, 55, white, width - 71, 750);
      const end = x + Math.min(width - 71, ctx.measureText(value).width);
      text(suffix, end + 9, 122, 20, mint, 66, 700);
      text(caption, x, 162, 19, mist, width, 500);
    }

    // The route period and brand stay outside the map, including on small screens.
    if (icon) {
      ctx.save();
      ctx.filter = 'brightness(0) invert(1)';
      ctx.drawImage(icon, 34, 16, 48, 48 * icon.height / icon.width);
      ctx.restore();
    }
    text('Direct2Logbook', icon ? 94 : 36, 39, 27, white, 315, 750);
    text(range || 'Flight summary', 964, 39, 22, white, 520, 550, 'right');
    rect(36, 70, 928, 1, '#39516a');
    rect(36, 69, 54, 3, mint);
    const [value, label] = distance(mileage.total_nm, unit);
    const laps = mileage.total_nm == null ? 'Distance unavailable'
      : number(mileage.total_nm * 1.852 / 40075, 1) + '× around Earth';
    headline(value, label + (missing ? '*' : ''), laps, 36, 395);
    headline(number(stats.hours, 1), 'hr', number(stats.average, 1) + ' hr per flight', 470, 253);
    headline(number(stats.flights), stats.flights === 1 ? 'flight' : 'flights',
      number(stats.countries) + (stats.countries === 1 ? ' country' : ' countries'), 760, 206);

    ctx.translate(0, (top + map.height) / scale);
    rect(0, 0, 1000, 171, dark ? '#132e46' : '#f7fafc');
    rect(357, 29, 1, 113, line);
    rect(654, 29, 1, 113, line);
    text('LONGEST LEG', 36, 35, 16, accent, 298, 750);
    const flight = stats.longest;
    if (flight) {
      const [from, to] = flight.route;
      text(from, 36, 79, 35, ink, 103, 750);
      text(to, 320, 79, 35, ink, 103, 750, 'right');
      // Aircraft on a dotted course between the two airport codes.
      for (let x = 142; x <= 214; x += 8) rect(x, 78, 3, 2, accent);
      ctx.save();
      ctx.translate(178, 79);
      ctx.fillStyle = accent;
      ctx.beginPath();
      [[17,0],[12,3],[4,3],[-5,16],[-8,16],[-4,3],[-12,2],[-15,7],[-17,7],
        [-15,0],[-17,-7],[-15,-7],[-12,-2],[-4,-3],[-8,-16],[-5,-16],[4,-3],[12,-3]]
        .forEach(([x, y]) => ctx.lineTo(x, y));
      ctx.fill();
      ctx.restore();
      const day = new Date(flight.date + 'T00:00:00Z').toLocaleDateString('en-US',
        {timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric'});
      text(distance(flight.nm, unit).join(' ') + '  ·  ' + number(flight.hours, 1) + ' hr  ·  ' + day,
        36, 128, 17, muted, 286, 550);
    } else {
      text('No measured single-leg flights', 36, 88, 19, muted, 285);
    }

    text('MOST VISITED', 391, 35, 16, accent, 221, 750);
    if (!stats.top.length) text('No mapped visits', 391, 89, 19, muted, 220);
    stats.top.forEach(([code, count], i) => {
      const y = 70 + i * 30;
      text('0' + (i + 1), 391, y, 15, muted, 27);
      text(code, 430, y, 21, ink, 82, 700);
      text(number(count) + (count === 1 ? ' visit' : ' visits'), 620, y, 18, muted, 103, 550, 'right');
    });

    text('HOURS BY AIRCRAFT', 687, 35, 16, accent, 277, 750);
    let angle = -Math.PI / 2;
    stats.fleet.forEach(([name, hours], i) => {
      const arc = stats.hours ? 2 * Math.PI * hours / stats.hours : 0;
      const gap = stats.fleet.length > 1 ? Math.min(.035, arc / 4) : 0;
      ctx.strokeStyle = fleetBlues[i];
      ctx.lineWidth = 13;
      ctx.beginPath();
      ctx.arc(729, 100, 36, angle + gap, angle + arc - gap);
      ctx.stroke();
      angle += arc;
      const y = 100 + (i - (stats.fleet.length - 1) / 2) * 30;
      rect(793, y - 5, 10, 10, fleetBlues[i]);
      text(name, 814, y, 18, ink, 78, 700);
      text(number(hours, 1), 964, y, 18, muted, 68, 600, 'right');
    });
    text(number(stats.airports) + (stats.airports === 1 ? ' airport' : ' airports'), 36, 204, 24, white, 207, 700);
    rect(252, 191, 1, 26, '#58738a');
    text(number(stats.new_airports) + (stats.new_airports === 1 ? ' new airport' : ' new airports'),
      278, 204, 24, mint, 315, 700);
    text('direct2logbook.com', 964, 204, 20, mist, 307, 550, 'right');
    if (missing) text('* Distance excludes ' + number(mileage.unavailable) + ' unresolved ' +
      (mileage.unavailable === 1 ? 'flight' : 'flights'), 36, 245, 16, mist, 928, 500);
    return output;
  }
  if (typeof module !== 'undefined') module.exports = {report, distance};
  else root.routeMapReport = report;
}(typeof window === 'undefined' ? {} : window));
