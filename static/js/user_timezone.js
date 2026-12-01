// The server computes today's date from this IANA zone, rather than trusting a date string.
(() => {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (zone) document.cookie = `d2l_timezone=${encodeURIComponent(zone)}; Path=/; SameSite=Lax${location.protocol === 'https:' ? '; Secure' : ''}`;
  } catch { /* Older clients retain the server's UTC fallback. */ }
})();
