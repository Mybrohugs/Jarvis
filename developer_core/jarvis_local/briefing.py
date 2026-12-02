"""Feature 4: morning briefing (text for the voice + a push to the iPhone).

Sources: greeting/date, weather (Open-Meteo, no key; city set by the user), phone queue,
yesterday's actions, jarvis doctor summary. Google Calendar stays off: its tokens live in the
Telegram bot root, which JARVIS does not touch.
"""
from __future__ import annotations
import datetime
import json
import re
import urllib.parse
import urllib.request

DAYS = ('понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота', 'воскресенье')
MONTHS = ('января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября',
          'ноября', 'декабря')
WMO = {0: 'ясно', 1: 'преимущественно ясно', 2: 'переменная облачность', 3: 'пасмурно', 45: 'туман', 48: 'туман',
       51: 'морось', 53: 'морось', 55: 'сильная морось', 61: 'небольшой дождь', 63: 'дождь', 65: 'сильный дождь',
       66: 'ледяной дождь', 67: 'ледяной дождь', 71: 'небольшой снег', 73: 'снег', 75: 'сильный снег', 77: 'снежная крупа',
       80: 'ливень', 81: 'ливни', 82: 'сильные ливни', 85: 'снегопад', 86: 'сильный снегопад', 95: 'гроза',
       96: 'гроза с градом', 99: 'гроза с градом'}


def _get(url, timeout=8):
    req = urllib.request.Request(url, headers={'User-Agent': 'JARVIS-local/1'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if r.status != 200:
            raise OSError('HTTP %d' % r.status)
        return json.loads(r.read(200_000))


def _city_variants(name):
    """Declined Russian city name -> candidate nominatives: «москве» -> «москва», «питере» -> «питер».
    Only exact hits are accepted by geocode(), so the order here only costs extra lookups."""
    words = name.split()
    if not words:
        return [name]

    def stems(w):
        out = [w]
        if len(w) > 3 and w.endswith('е'):
            out += [w[:-1] + 'а', w[:-1] + 'я', w[:-1], w[:-1] + 'ь']
        if len(w) > 3 and w.endswith('ы'):
            out += [w[:-1] + 'а', w[:-1]]
        if len(w) > 3 and w.endswith(('и', 'у', 'ю')):
            out += [w[:-1] + 'ь', w[:-1]]
        if len(w) > 4 and w.endswith(('ем', 'ом')):
            out += [w[:-2] + 'ий', w[:-2] + 'ой', w[:-2]]
        return [x for x in dict.fromkeys(out) if len(x) >= 2]
    cands = [' '.join(words[:-1] + [v]) for v in stems(words[-1])]
    if len(words) > 1:  # «в нижнем новгороде»: every word is declined — try the combinations
        import itertools
        for combo in itertools.islice(itertools.product(*(stems(w) for w in words)), 12):
            cands.append(' '.join(combo))
    return [c for c in dict.fromkeys(cands) if c]


def signed(n):
    n = int(n)
    return 'плюс %d' % n if n > 0 else ('минус %d' % -n if n < 0 else 'ноль')


def deg(n):
    n = abs(int(n))
    return 'градус' if n % 10 == 1 and n % 100 != 11 else (
        'градуса' if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 'градусов')


class Briefing:
    def __init__(self, router, fetch=_get, now=None):
        self.r, self.fetch = router, fetch
        self.now = now or (lambda: datetime.datetime.now().astimezone())
        self.cfg_file = router.ws.state / 'briefing_config.json'

    def config(self):
        try:
            return json.loads(self.cfg_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {'time': '08:00'}

    def geocode(self, city):
        """City name -> coordinates; does NOT touch the saved briefing config.
        Weather questions arrive declined («в москве», «в питере»): try nominative candidates
        and accept only a hit that matches the candidate itself, so «москве» can't land in Mosquero."""
        for cand in _city_variants(city):
            data = self.fetch('https://geocoding-api.open-meteo.com/v1/search?' +
                              urllib.parse.urlencode({'name': cand, 'count': 3, 'language': 'ru'}))
            for h in data.get('results') or []:
                res, want = h.get('name', '').lower().replace('ё', 'е'), cand.lower().replace('ё', 'е')
                if res == want:  # exact only: «москве» must not land in Mosquero, «пите» not in Piteå
                    return {'city': h.get('name'), 'lat': h['latitude'], 'lon': h['longitude'],
                            'tz': h.get('timezone', 'auto'), 'country': h.get('country')}
        raise ValueError('Город не найден: ' + city)

    def set_city(self, city):
        if not isinstance(city, str) or not 2 <= len(city) <= 60:
            raise ValueError('Укажите город')
        g = self.geocode(city)
        cfg = {**self.config(), 'city': g['city'], 'lat': g['lat'], 'lon': g['lon'], 'tz': g['tz']}
        self.cfg_file.write_text(json.dumps(cfg, ensure_ascii=False), encoding='utf-8')
        return {'status': 'PASS', 'city': cfg['city'], 'country': g.get('country')}

    def weather_now(self, city=''):
        """Current weather for the asked city (or the saved one); the saved city stays unchanged."""
        cfg = self.config()
        if city and city.lower() != str(cfg.get('city') or '').lower():
            cfg = {**cfg, **self.geocode(city)}
        if 'lat' not in cfg:
            raise ValueError('Город не задан. Скажите: мой город — Москва.')
        return {'status': 'PASS', 'speech': self.weather(cfg)}

    def weather(self, cfg):
        if 'lat' not in cfg:
            return 'Погода: город не задан.'
        q = urllib.parse.urlencode({'latitude': cfg['lat'], 'longitude': cfg['lon'], 'timezone': cfg.get('tz', 'auto'),
                                    'current': 'temperature_2m,weather_code',
                                    'daily': 'temperature_2m_max,temperature_2m_min,precipitation_probability_max',
                                    'forecast_days': 1})
        d = self.fetch('https://api.open-meteo.com/v1/forecast?' + q)
        t = round(d['current']['temperature_2m'])
        desc = WMO.get(d['current'].get('weather_code'), 'без осадков')
        hi, lo = round(d['daily']['temperature_2m_max'][0]), round(d['daily']['temperature_2m_min'][0])
        rain = d['daily'].get('precipitation_probability_max', [None])[0]
        text = '%s сейчас %s %s, %s. Днём до %s, ночью до %s.' % (
            cfg.get('city', ''), signed(t), deg(t), desc, signed(hi), signed(lo))
        if rain is not None and rain >= 50:
            text += ' Вероятность осадков %d%%, возьмите зонт.' % rain
        return text

    def build(self, doctor_summary=None):
        now = self.now()
        hour = now.hour
        profile = self.r.profile.load()
        who = profile.get('name') or 'сэр'
        greet = ('Доброе утро, %s.' if 5 <= hour < 12 else ('Добрый день, %s.' if hour < 18 else 'Добрый вечер, %s.')) % who
        parts = [greet, 'Сегодня %s, %d %s.' % (DAYS[now.weekday()], now.day, MONTHS[now.month - 1])]
        try:
            parts.append(self.weather(self.config()))
        except Exception:
            parts.append('Погоду получить не удалось.')
        try:
            from .web_answer import search
            news = search('главные новости сегодня', limit=5)
            seen, titles = set(), []
            for r in news:
                title = re.sub(r'\s+', ' ', r['title']).strip(' .-–—')
                key = title.lower()[:40]
                if title and key not in seen and not re.search(r'youtube|видео|смотреть', title, re.I):
                    seen.add(key)
                    titles.append(title)
                if len(titles) >= 3:
                    break
            if titles:
                parts.append('В новостях: %s.' % '; '.join(titles))
        except Exception:
            pass  # no search running: the briefing still has the date, weather and reminders
        try:
            from . import platforms
            if platforms.IS_MACOS:
                from .mac_apps import calendar_events
                events = calendar_events(0)
                if events:
                    parts.append('В календаре сегодня: %s.' % '; '.join(
                        '%02d:%02d %s' % (e['hh'], e['mm'], e['title']) for e in events[:4]))
        except Exception:
            pass  # Calendar.app closed to us: the briefing just skips it
        hobbies = [f['text'] for f in profile.get('facts', []) if f['kind'] == 'hobby']
        if hobbies and now.weekday() >= 5:  # weekends: a nod to what the user loves
            parts.append('Выходной — отличный повод для: %s.' % hobbies[now.toordinal() % len(hobbies)])
        try:
            today = [i for i in self.r.reminders.items
                     if datetime.datetime.fromisoformat(i['due']).date() == now.date()]
        except Exception:
            today = []
        if today:
            parts.append('Напоминания на сегодня: %s.' % '; '.join(
                '%s — %s' % (i['due'][11:16], i['text']) for i in today[:4]))
        pending = [i for i in self.r.phone_queue_items() if i['status'] == 'pending' and not i.get('auto')]
        if pending:
            parts.append('С телефона ждут %d запрос(а). Первый: %s.' % (len(pending), pending[0]['text'][:80]))
        if doctor_summary:
            parts.append(doctor_summary)
        text = ' '.join(parts)
        out = {'status': 'PASS', 'text': text, 'utc': datetime.datetime.now(datetime.timezone.utc).isoformat()}
        (self.r.ws.state / 'briefing_latest.json').write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
        self.r.ws.journal.record('briefing', 'PASS', chars=len(text), rollback=[])
        return out
