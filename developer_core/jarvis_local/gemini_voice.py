"""JARVIS voice from Google Gemini TTS (official API, prebuilt synthetic voices; Russian supported).

Same HTTP contract as voice_server.py (127.0.0.1:10791, GET /health, POST /speak -> audio/wav),
so the gateway, executor and voice loop need no changes. The API key is stored with Windows
user DPAPI in <DEV>/.gemini-dev (the macOS Keychain on a Mac) and is never printed or logged.
Only the reply text JARVIS is about to say is sent to Google; replies are cached by text hash,
so frequent phrases are sent once.

  python -m developer_core.jarvis_local.gemini_voice set-key        (asks for the key, hidden input)
  python -m developer_core.jarvis_local.gemini_voice samples        (renders voice samples)
  python -m developer_core.jarvis_local.gemini_voice serve --voice Schedar --effect robot-3
"""
from __future__ import annotations
import argparse
import base64
import getpass
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
import wave
from . import voice_dsp
from .qwen_bank import bank_key
from .session import Denied

DEV_ROOT = Path(__file__).resolve().parents[2]
ROOT = DEV_ROOT / '.gemini-dev'
HOST = 'generativelanguage.googleapis.com'
MODEL = 'gemini-3.8-flash-tts'
DEFAULT_VOICE = 'Schedar'  # chosen by the user
DEFAULT_EFFECT = 'robot-3'  # film-assistant polish + strong machine timbre, chosen by the user
VOICES = ('Charon', 'Orus', 'Iapetus', 'Algenib', 'Rasalgethi', 'Sadaltager', 'Gacrux', 'Schedar',
          'Alnilam', 'Enceladus', 'Umbriel', 'Achird', 'Algieba', 'Fenrir', 'Puck', 'Kore')
STYLE = ('Спокойный, вежливый и уверенный британский дворецкий-ассистент: ровный бархатный голос, '
         'лёгкая ирония, чёткая дикция, темп чуть быстрее обычного, без долгих пауз.')
MAX_TEXT = 1000
# Long answers (web answers are up to 900 chars) go to the local Piper voice: Gemini needs 7-13 s per
# sentence and its free tier is ~10 phrases/day, so the phone heard one sentence and then silence.
LONG_TEXT = 250
# Each TTS model has its own free daily quota (10 phrases/day each in 10.2026), so a 429 moves on to the
# next one with the same voice. True = the style goes as speech metadata; False = older models that
# only take the style as an instruction in front of the text.
MODELS = (('gemini-3.8-flash-tts', True), ('gemini-3.8-flash-lite-tts', True),
          ('gemini-3.1-flash-tts-preview', False), ('gemini-2.5-flash-preview-tts', False))
INLINE_STYLE = 'Say in a calm, warm, low British butler voice, slightly faster than usual, in Russian: '
REST_S = 1800  # a model that answered 429 is skipped for half an hour
# offline fallback: frequent replies pre-recorded with the local Qwen3-TTS voice (qwen_bank.py)
LOCAL_BANK = Path.home() / 'Documents' / 'Codex' / 'JARVIS-my-voice' / 'local_voice' / 'bank'
PREF_FILE = ROOT / 'voice-pref.json'  # the voice chosen by a voice command survives restarts


class KeyStore:
    def __init__(self, root=ROOT, name='gemini-key', label='JARVIS Gemini DEV', service='Gemini'):
        self.root, self.name, self.label, self.service = Path(root), name, label, service
        self.path = self.root / (name + '.bin')

    def save(self, key):
        key = re.sub(r'[\x00-\x20\x7f]', '', key or '')  # Ctrl+V in a hidden prompt adds control chars
        if not re.fullmatch(r'[\x21-\x7e]{20,300}', key):
            raise Denied('This does not look like a %s API key (%d characters after cleanup)' % (self.service, len(key)))
        from . import platforms
        storage = platforms.protect_data(key, self.label, self.path)
        return {'status': 'SAVED', 'storage': storage}

    def configured(self):
        return self.path.is_file()

    def load(self):
        if not self.path.is_file() or self.path.stat().st_size > 65536:
            raise Denied('%s key is not configured: run set-key' % self.service)
        from . import platforms
        try:
            return platforms.unprotect_data(self.path, self.label)
        except Exception:
            raise Denied('Cannot unlock the %s key for this OS user' % self.service) from None


def _https(path, body, key):
    conn = http.client.HTTPSConnection(HOST, timeout=20)  # a slow Gemini must not hold the phone: Piper takes over
    try:
        conn.request('POST', path, body=json.dumps(body).encode('utf-8'),
                     headers={'Content-Type': 'application/json', 'x-goog-api-key': key})
        r = conn.getresponse()
        raw = r.read(20_000_001)
        if r.status != 200:
            try:
                msg = json.loads(raw).get('error', {}).get('message', '')
            except ValueError:
                msg = ''
            raise Denied('Gemini HTTP %d %s' % (r.status, msg[:160].replace(key, '***')))
        return json.loads(raw)
    except (OSError, http.client.HTTPException) as exc:
        raise Denied('Gemini unreachable: ' + type(exc).__name__) from None
    finally:
        conn.close()


def request_body(text, voice, style=STYLE, model=MODEL, metadata=True):
    content = {'type': 'text', 'text': text, 'annotations': [{'type': 'speech_metadata', 'style': style}]}         if metadata else {'type': 'text', 'text': INLINE_STYLE + text}
    return {'model': model,
            'input': [{'type': 'user_input', 'content': [content]}],
            'response_format': {'type': 'audio'},
            'generation_config': {'speech_config': [{'voice': voice}]}}


def audio_from(response):
    """Find the base64 audio in an Interactions response; returns WAV bytes."""
    for step in response.get('steps') or []:
        for part in step.get('content') or []:
            data = part.get('data') if isinstance(part, dict) else None
            if data:
                raw = base64.b64decode(data)
                return raw if raw[:4] == b'RIFF' else pcm_to_wav(raw)
    raise Denied('Gemini returned no audio')


def pcm_to_wav(pcm, rate=24000):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def load_pref():
    """The voice chosen by a voice command survives restarts; returns (voice, effect) or None."""
    try:
        data = json.loads(PREF_FILE.read_text(encoding='utf-8'))
        if isinstance(data, dict) and data.get('voice') in VOICES:
            effect = data.get('effect')
            return data['voice'], effect if effect is None or effect in voice_dsp.FILM else None
    except (OSError, ValueError):
        pass
    return None


def ask_voice_server(voice, port=10791, transport=http.client.HTTPConnection):
    """Ask the running voice server (this Mac only) to switch the voice; returns the server reply."""
    conn = transport('127.0.0.1', port, timeout=10)
    try:
        conn.request('POST', '/voice', body=json.dumps({'voice': voice}).encode('utf-8'),
                     headers={'Content-Type': 'application/json'})
        r = conn.getresponse()
        raw = r.read(100_001)
        try:
            out = json.loads(raw)
        except ValueError:
            out = {}
        if r.status != 200:
            raise Denied('Voice server: HTTP %d %s' % (r.status, str(out.get('error', ''))[:120]))
        return out
    except (OSError, http.client.HTTPException) as exc:
        raise Denied('Voice server is not running: ' + type(exc).__name__) from None
    finally:
        conn.close()


def piper_local(text):
    """Local Piper 'Denis' voice (verified worker, CPU, no network), any length up to MAX_TEXT."""
    import numpy as np
    parts, cur = [], ''
    for sentence in re.findall(r'[^.!?…]+[.!?…]*\s*', text) or [text]:
        if cur and len(cur) + len(sentence) > 450:
            parts.append(cur)
            cur = ''
        cur += sentence
    if cur.strip():
        parts.append(cur)
    gap = np.zeros(int(voice_dsp.RATE * 0.2))
    chunks = []
    for part in parts:
        chunks += [_piper_once(part.strip()[:500]), gap]
    return np.concatenate(chunks[:-1]), voice_dsp.RATE


_daemon = None


def _piper_once(text):
    """Long-lived Piper (model loaded once, <1 s a phrase); the one-shot verified worker if it fails."""
    global _daemon
    from .voice_style import synthesize
    try:
        if _daemon is None:
            from ..piper_voice import PiperVoice
            from .piper_daemon import PiperDaemon
            root = PiperVoice(None).model()
            if root is None:
                raise OSError('Piper voice not installed')
            _daemon = PiperDaemon(root)
        x, rate = voice_dsp.wav_to_array(_daemon.speak(text))
        return x
    except Exception:
        return synthesize(text)


class GeminiVoice:
    device = 'gemini'

    def __init__(self, voice=DEFAULT_VOICE, keys=None, transport=_https, cache=None, effect=DEFAULT_EFFECT,
                 bank=LOCAL_BANK, local=None):
        if voice not in VOICES:
            raise Denied('Unknown Gemini voice: %s' % voice)
        if effect is not None and effect not in voice_dsp.FILM:
            raise Denied('Unknown voice effect: %s' % effect)
        self.voice, self.keys, self.transport, self.effect = voice, keys or KeyStore(), transport, effect
        self.cache = Path(cache or ROOT / 'cache')
        self.cache.mkdir(parents=True, exist_ok=True)
        self.bank = Path(bank) if bank else None
        self.local = local  # text -> (samples, rate): the offline Piper voice (serve passes piper_local)
        self.lock = threading.Lock()
        self.start = (voice, effect)  # 'default' restores this pair
        self.rest_file = self.cache / 'resting.json'  # survives restarts: no 4 refused requests per restart
        try:
            self.resting = {k: float(v) for k, v in json.loads(self.rest_file.read_text(encoding='utf-8')).items()}
        except (OSError, ValueError, AttributeError):
            self.resting = {}  # model -> time until which it is skipped (quota used up)

    def _generate(self, text):
        """Try the models in order; a used-up quota moves on, being offline does not (every model is offline)."""
        last = None
        for model, metadata in MODELS:
            if self.resting.get(model, 0) > time.time():
                continue
            try:
                return audio_from(self.transport('/v1beta/interactions',
                                                 request_body(text, self.voice, model=model, metadata=metadata),
                                                 self.keys.load()))
            except Denied as exc:
                last = exc
                if 'unreachable' in str(exc):
                    raise
                if ' 429 ' in str(exc):
                    daily = 'per day' in str(exc) or 'PerDay' in str(exc)
                    self.resting[model] = time.time() + (6 * 3600 if daily else REST_S)
                    try:
                        self.rest_file.write_text(json.dumps(self.resting), encoding='utf-8')
                    except OSError:
                        pass
        raise last or Denied('Gemini: every voice model is resting (daily quota)')

    def _generate_long(self, text):
        """Long answer when no local voice is installed: Gemini too, chunked per sentence with
        0.2 s gaps. Every chunk is cached separately, so repeated phrases cost no quota."""
        import numpy as np
        parts, cur = [], ''
        for sentence in re.findall(r'[^.!?…]+[.!?…]*\s*', text) or [text]:
            if cur and len(cur) + len(sentence) > 450:
                parts.append(cur)
                cur = ''
            cur += sentence
        if cur.strip():
            parts.append(cur)
        gap = np.zeros(int(voice_dsp.RATE * 0.2))
        chunks = []
        for part in parts:
            part = part.strip()[:500]
            hit = self._hit(part)
            if hit.is_file():
                raw = hit.read_bytes()
            else:
                with self.lock:
                    raw = self._generate(part)
                tmp = hit.with_suffix('.tmp')
                tmp.write_bytes(raw)
                os.replace(tmp, hit)
            chunks += [voice_dsp.wav_to_array(raw)[0], gap]
        return voice_dsp.to_wav(np.concatenate(chunks[:-1]), voice_dsp.RATE)

    def set_voice(self, voice, effect='__keep__'):
        """Runtime voice switch (the phone/voice command); 'default' restores the startup voice. Persisted."""
        with self.lock:
            if voice == 'default':
                voice, effect = self.start
                try:
                    PREF_FILE.unlink()
                except OSError:
                    pass
            else:
                if voice not in VOICES:
                    raise Denied('Unknown Gemini voice: %s' % voice)
                if effect == '__keep__':
                    effect = self.effect
                if effect is not None and effect not in voice_dsp.FILM:
                    raise Denied('Unknown voice effect: %s' % effect)
                try:
                    PREF_FILE.write_text(json.dumps({'voice': voice, 'effect': effect}), encoding='utf-8')
                except OSError:
                    pass
            self.voice, self.effect = voice, effect
        return {'status': 'PASS', 'style': self.style}

    @property
    def style(self):
        return '%s/%s' % (self.voice, self.effect or 'clean')

    def _hit(self, text):
        key = hashlib.sha256((MODEL + '|' + self.voice + '|' + STYLE + '|' + text).encode('utf-8')).hexdigest()[:32]
        return self.cache / (key + '.wav')

    def cached(self, text):
        return self._hit(text.strip()).is_file()

    def speak(self, text, local=False):
        text = text.strip()
        if not 1 <= len(text) <= MAX_TEXT:
            raise ValueError('text must be 1..%d characters' % MAX_TEXT)
        hit = self._hit(text)  # the cache keeps Gemini's raw audio, so the effect can change freely
        if hit.is_file():
            data = hit.read_bytes()
        elif (local or len(text) > LONG_TEXT) and self.local is not None:
            return self._finish(*self.local(text))
        elif len(text) > LONG_TEXT:  # no local voice here: stay in the same Gemini voice, chunked
            data = self._generate_long(text)
        else:
            try:
                with self.lock:
                    data = self._generate(text)
            except Denied:  # offline or rate-limited: pre-recorded phrase, else the local Piper voice
                local = self.bank / (bank_key(text) + '.wav') if self.bank else None
                if local is not None and local.is_file():
                    data = local.read_bytes()
                elif self.local is not None:
                    return self._finish(*self.local(text))
                else:
                    raise
            else:
                tmp = hit.with_suffix('.tmp')
                tmp.write_bytes(data)
                os.replace(tmp, hit)
        if self.effect is None:
            return data
        return self._finish(*voice_dsp.wav_to_array(data))

    def _finish(self, x, rate):
        if self.effect is None:
            return voice_dsp.to_wav(x, rate)
        return voice_dsp.to_wav(voice_dsp.film(x, rate, self.effect), rate)


def take_clipboard():
    """Read the copied key and clear the clipboard so it does not linger there."""
    from . import platforms
    text = platforms.clipboard_get()
    if not text:
        raise Denied('Clipboard has no text: copy the key first')
    platforms.clipboard_set('')
    return text


def paced_prewarm(voice, phrases, pause=25.0, sleep=time.sleep):
    """Cache frequent replies without tripping the free-tier limit; stops at the first refusal."""
    done = 0
    for p in phrases:
        if voice.cached(p):
            continue
        try:
            voice.speak(p)
            done += 1
        except Exception as exc:
            print('VOICE PREWARM stopped:', str(exc)[:120], flush=True)
            break
        sleep(pause)
    print('VOICE PREWARM done: %d new phrases cached' % done, flush=True)
    return done


SAMPLE = 'Добрый вечер, сэр. Все системы в норме. Громкость двадцать, PlayStation на экране. Чем могу помочь?'


def main(argv=None):
    ap = argparse.ArgumentParser(description='JARVIS voice from Gemini TTS')
    sub = ap.add_subparsers(dest='cmd', required=True)
    k = sub.add_parser('set-key')
    k.add_argument('--from-clipboard', action='store_true', help='read the copied key, then clear the clipboard')
    s = sub.add_parser('samples')
    s.add_argument('--out', default=str(ROOT / 'samples'))
    s.add_argument('--voices', default='Charon,Orus,Iapetus,Algenib,Rasalgethi,Sadaltager,Gacrux,Schedar')
    v = sub.add_parser('serve')
    v.add_argument('--voice', default=DEFAULT_VOICE)
    v.add_argument('--effect', default=DEFAULT_EFFECT, help='film-1..3, robot-1..3 or none')
    v.add_argument('--port', type=int, default=10791)
    v.add_argument('--prewarm', action='store_true', help='cache frequent replies slowly (free tier: 3 req/min)')
    a = ap.parse_args(argv)
    if a.cmd == 'set-key':
        if a.from_clipboard:
            print(json.dumps(KeyStore().save(take_clipboard())))
        else:
            print(json.dumps(KeyStore().save(getpass.getpass('Gemini API key (input hidden): '))))
        return 0
    if a.cmd == 'samples':
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        for i, name in enumerate(a.voices.split(','), 1):
            voice = GeminiVoice(name.strip(), effect=None)  # raw samples for choosing
            if i > 1 and not voice.cached(SAMPLE):
                time.sleep(21)  # free tier: 3 requests per minute
            data = voice.speak(SAMPLE)
            (out / ('%d_%s.wav' % (i, name.strip()))).write_bytes(data)
            print('OK', i, name.strip(), flush=True)
        return 0
    from .voice_server import build, prewarm_phrases
    pref = load_pref()  # a voice chosen by a voice command wins over the command line
    if pref:
        a.voice, a.effect = pref[0], pref[1] or 'none'
    voice = GeminiVoice(a.voice, effect=None if a.effect == 'none' else a.effect, local=piper_local)
    # load the Piper model now (~5 s) so the first answer from the phone does not wait for it
    threading.Thread(target=lambda: _piper_once('Готов.'), daemon=True).start()
    voice.keys.load()  # fail fast without a key
    server = build(voice, a.port)
    print('VOICE SERVER ready on 127.0.0.1:%d engine=gemini voice=%s effect=%s' % (a.port, a.voice, a.effect), flush=True)
    if a.prewarm:
        threading.Thread(target=paced_prewarm, args=(voice, prewarm_phrases()), daemon=True).start()
    server.serve_forever()


if __name__ == '__main__':
    sys.exit(main())
