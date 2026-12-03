"""Feature 8: "Эй, Джарвис" at the PC — wake word -> phrase -> plan -> allowlisted action -> voice reply.

Wake word: openWakeWord pretrained "hey_jarvis" (Apache-2.0). STT: faster-whisper "small" (CPU int8).
Planning: rules first, then local LLM (same CaMeL-lite guards). Voice can run ONLY the tasks the
user already allowed for the phone, plus read-only status tasks; everything else is refused with
"подтвердите в консоли". Audio is processed in memory and never saved; the journal keeps task names.
Protocol (feature 11): scenes are announced before they run and reported after.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
import numpy as np
from .llm_planner import understand_smart
from .phone_executor import ALLOWED as PHONE_ALLOWED, speech_for, validate
from .pwa_gateway import fetch_speech
from .router import UnifiedTaskRouter
from .session import Denied, TrustedLocalSession

RATE = 16000
FRAME = 1280  # 80 ms, what openWakeWord expects
READ_TASKS = ('status', 'doctor', 'briefing', 'media-status', 'audit', 'phone-queue', 'profile-show',
              'cal-events', 'translate', 'repeat-last', 'mac-battery', 'weather-now',
              'zh-lesson', 'zh-quiz', 'zh-answer', 'zh-dialogue', 'zh-progress', 'zh-echo',
              'money-add', 'money-sum', 'money-list', 'money-remove')
WAKE_THRESHOLD = 0.15  # owner's voice peaks 0.19-0.42, room noise stays <= 0.07; lower = more sensitive
BARGE_THRESHOLD = 0.45  # interrupting JARVIS mid-reply needs a loud clear wake: his own voice must not trip it
FOLLOWUP_WINDOW = 10.0  # seconds of listening for a follow-up after each answer
FOLLOWUP_MAX = 3  # turns without the wake word; then back to "Эй, Джарвис"
STOP_WORDS = re.compile(r'^(?:стоп|хватит|всё|все|достаточно|отстань|замолчи|молчать|тихо)[.!]?$', re.I)


def speech_chunks(text, fetch=None):
    """Answer text -> WAV chunks. [[zh:你好]] segments get the macOS Chinese voice, the rest JARVIS's."""
    if fetch is None:
        fetch = fetch_speech
    from .chinese_tutor import ZH_SEG
    if not ZH_SEG.search(text):
        return [fetch(text)]
    chunks, pos = [], 0
    for m in ZH_SEG.finditer(text):
        ru = text[pos:m.start()].strip(' .,—')
        if ru:
            chunks.append(fetch(ru))
        try:
            from .chinese_tutor import zh_audio
            chunks.append(zh_audio(m.group(1)))
        except Exception:
            pass  # no Chinese voice available: the printed text still shows the hanzi
        pos = m.end()
    tail = text[pos:].strip(' .,—')
    if tail:
        chunks.append(fetch(tail))
    return chunks


def say(text, speak=None, play=None):
    """Speak with the user's JARVIS voice; fall back to silence (text is printed anyway)."""
    from .chinese_tutor import display
    print('JARVIS:', display(text), flush=True)
    try:
        chunks = speech_chunks(text, speak)
    except Exception:
        return False
    if play is None:
        from . import platforms
        play = platforms.play_wav
    for data in chunks:
        play(data)
    return True


def beep():
    try:
        from . import platforms
        platforms.beep(880, 120)
    except Exception:
        pass


class VoiceAssistant:
    def __init__(self, workspace, router=None, planner=understand_smart, speak=say):
        self.router = router or UnifiedTaskRouter(
            TrustedLocalSession.phone_allowlist(PHONE_ALLOWED), workspace)
        self.planner, self.speak = planner, speak

    def handle(self, text):
        """One recognised phrase -> spoken answer. Returns the answer text (also for tests)."""
        text = (text or '').strip()
        if len(text) < 2:
            return None
        from .chinese_tutor import route as zh_route
        zh = zh_route(self.router.ws.state, text)  # an active quiz/dialogue claims the next phrase
        if zh:
            try:
                result = self.router.dispatch(zh[0], **zh[1])
                answer = result.get('speech', 'Готово.')
            except Denied as exc:
                answer = 'Не получилось: %s.' % str(exc)[:80]
            self.router.ws.journal.record('voice-command', 'PASS', tasks=[zh[0]], chars=len(text),
                                          source='zh-mode', rollback=[])
            try:
                (self.router.ws.state / 'last_speech.json').write_text(
                    json.dumps({'speech': answer}, ensure_ascii=False), encoding='utf-8')
            except OSError:
                pass
            self.speak(answer)
            return answer
        plan = self.planner(text)
        if plan['intent'] != 'plan':
            answer = 'Это я не выполняю.' if plan['intent'] == 'refused' else 'Не понял, повторите, пожалуйста.'
            self.speak(answer)
            return answer
        answers = []
        for step in plan['steps']:
            task, args = step['task'], step['args']
            try:
                if task in READ_TASKS:
                    result = self.router.dispatch(task, **args)
                    answers.append(self._read_answer(task, result))
                    continue
                task, args = validate({'task': task, 'args': args})  # same allowlist as the phone
                if task == 'media-scene':
                    names = {'game': 'игры', 'movie': 'кино', 'night': 'сна'}
                    self.speak('Сэр, включаю режим %s.' % names[args['name']])  # protocol: announce first
                result = self.router.dispatch(task, **args)
                answers.append(speech_for(task, result))
            except Denied as exc:
                answers.append('Это нужно подтвердить кодом в консоли.' if 'allowlisted' in str(exc) or
                               'Not an' in str(exc) else 'Не получилось: %s.' % str(exc)[:80])
        answer = ' '.join(a for a in answers if a)
        labels = [s['task'] + (':' + s['args'].get('name', '') if s['task'] == 'media-scene' else '')
                  for s in plan['steps']]
        try:  # learn the habit and answer in the user's style
            if not any(lb.startswith('profile-forget') for lb in labels):
                self.router.profile.observe(text, labels)
            answer = self.router.profile.adapt(answer)
        except Exception:
            pass
        self.router.ws.journal.record('voice-command', 'PASS', tasks=[s['task'] for s in plan['steps']],
                                      chars=len(text), source=plan.get('source'), rollback=[])
        try:  # «повтори» reads this back
            (self.router.ws.state / 'last_speech.json').write_text(
                json.dumps({'speech': answer}, ensure_ascii=False), encoding='utf-8')
        except OSError:
            pass
        self.speak(answer)
        return answer

    def handle_echo(self, audio):
        """Tone drill: the recording IS the answer (Russian STT of Chinese is useless, pitch is not)."""
        from . import chinese_tutor
        try:
            answer = chinese_tutor.echo_check(self.router.ws.state, audio)['speech']
        except Denied as exc:
            answer = 'Не получилось: %s.' % str(exc)[:80]
        self.router.ws.journal.record('voice-command', 'PASS', tasks=['zh-echo'], source='zh-echo', rollback=[])
        try:  # «повтори» reads this back
            (self.router.ws.state / 'last_speech.json').write_text(
                json.dumps({'speech': answer}, ensure_ascii=False), encoding='utf-8')
        except OSError:
            pass
        self.speak(answer)
        return answer

    @staticmethod
    def _read_answer(task, result):
        if task in ('doctor',):
            return result.get('summary', 'Готово.')
        if task == 'briefing':
            return result.get('text', '')
        if task == 'media-status':
            if result.get('power') != 'active':
                return 'Телевизор выключен.'
            return 'На экране %s, громкость %s.' % (result.get('input_title'), result.get('volume'))
        if task == 'profile-show':
            return result.get('speech', '')
        if task == 'phone-queue':
            n = len(result.get('pending', []))
            return 'С телефона ждут %d запрос(а).' % n if n else 'Очередь пуста.'
        if task == 'audit':
            from .intent import NAMES
            done = [NAMES.get(e.get('task', ''), e.get('task', '')) for e in result.get('entries', [])
                    if e.get('status') == 'PASS' and e.get('task') != 'voice-command'][-6:]
            return 'Последние действия: %s.' % '; '.join(done) if done else 'Журнал пока пуст.'
        if task in ('cal-events', 'translate', 'repeat-last', 'mac-battery') or task.startswith(('zh-', 'money-')):
            return result.get('speech', 'Готово.')
        return 'JARVIS на связи, всё работает.'


def record_phrase(stream_read, max_s=8.0, silence_s=0.8, min_s=0.6):
    """Collect audio after the wake word until a pause (simple energy VAD)."""
    frames, levels, quiet, heard = [], [], 0.0, 0.0  # durations in AUDIO seconds, not wall clock
    while heard < max_s:
        chunk = stream_read()
        frames.append(chunk)
        heard += len(chunk) / RATE
        level = float(np.sqrt(np.mean((chunk.astype(np.float32) / 32768) ** 2)))
        levels.append(level)
        noise = min(levels[:4])  # the quietest of the first frames ~ room noise
        quiet = 0.0 if level > max(0.012, noise * 3) else quiet + len(chunk) / RATE
        if quiet >= silence_s and heard >= min_s:
            break
    return np.concatenate(frames)


def followup_phrase(stream_read, window_s=FOLLOWUP_WINDOW):
    """Listen for a follow-up after the answer: real speech within window_s, else None.
    Same VAD as record_phrase, but a silent window ends the dialogue instead of recording."""
    audio = record_phrase(stream_read, max_s=window_s, silence_s=window_s, min_s=0.3)
    peak = float(np.abs(audio.astype(np.float32) / 32768).max()) if len(audio) else 0.0
    return audio if peak > 0.012 else None


class SoundDevicePlayer:
    def play(self, data):
        import io
        import wave
        import sounddevice as sd
        with wave.open(io.BytesIO(data)) as w:
            rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype='<i2' if width == 2 else np.uint8)
        x = pcm.reshape(-1, channels) if channels > 1 else pcm
        sd.play(x, rate)

    def active(self):
        import sounddevice as sd
        try:
            return sd.get_stream().active
        except RuntimeError:
            return False

    def stop(self):
        import sounddevice as sd
        sd.stop()


class AfplayPlayer:
    """macOS: afplay runs in its own process — a Python callback stream crackles while the mic is read."""

    def __init__(self):
        self.proc, self.tmp = None, None

    def play(self, data):
        import subprocess
        import tempfile
        with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as f:
            f.write(data)
            self.tmp = f.name
        self.proc = subprocess.Popen(['afplay', self.tmp], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def active(self):
        if self.proc is not None and self.proc.poll() is not None:
            self._cleanup()
        return self.proc is not None

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()
            self._cleanup()

    def _cleanup(self):
        self.proc = None
        Path(self.tmp).unlink(missing_ok=True)


class BargeInSpeaker:
    """Speaks while still listening: "Эй, Джарвис" during a reply stops it and starts a new command.
    Only the wake word interrupts (a plain "стоп" is too easily confused with JARVIS's own echo)."""

    def __init__(self, read, wake, fetch=fetch_speech, player=None, threshold=BARGE_THRESHOLD):
        self.read, self.wake, self.fetch = read, wake, fetch
        self.player = player or SoundDevicePlayer()
        self.threshold, self.interrupted = threshold, False

    def __call__(self, text):
        from .chinese_tutor import display
        print('JARVIS:', display(text), flush=True)
        if self.interrupted:  # the owner already cut in: stay quiet until the next command
            return False
        try:
            chunks = speech_chunks(text, self.fetch)
        except Exception:
            return False
        for data in chunks:
            self.player.play(data)
            while self.player.active():
                if max(self.wake.predict(self.read()).values()) >= self.threshold:
                    self.player.stop()
                    self.wake.reset()
                    self.interrupted = True
                    print('(перебили)', flush=True)
                    return False
        return True


def main():
    ap = argparse.ArgumentParser(description='"Эй, Джарвис" voice loop at the PC')
    ap.add_argument('--workspace', required=True)
    ap.add_argument('--whisper', default='small')
    ap.add_argument('--dictation-key', default='f9', help='hold to dictate into the active window; "" turns it off')
    a = ap.parse_args()
    import sounddevice as sd
    from faster_whisper import WhisperModel
    from openwakeword.model import Model
    wake = Model(wakeword_models=['hey_jarvis'], inference_framework='onnx')
    whisper = WhisperModel(a.whisper, device='cpu', compute_type='int8', cpu_threads=4)
    from .pwa_gateway import gigaam_text

    def stt_text(audio):  # GigaAM on the GPU when its server runs, else Whisper on the CPU
        text = gigaam_text(audio)
        if text is None:
            text = ' '.join(s.text for s in whisper.transcribe(audio, language='ru', beam_size=3, vad_filter=True)[0])
        return text.strip()
    stream = sd.InputStream(samplerate=RATE, channels=1, dtype='int16', blocksize=FRAME)
    stream.start()
    read = lambda: stream.read(FRAME)[0][:, 0].copy()  # noqa: E731
    from . import platforms
    speaker = BargeInSpeaker(read, wake, player=AfplayPlayer() if platforms.IS_MACOS else None)
    assistant = VoiceAssistant(a.workspace, speak=speaker)
    from .chinese_tutor import echo_claims
    held = None
    if a.dictation_key:
        try:
            from . import platforms
            from .dictation import Dictation

            dictation = Dictation(stt_text, assistant.router.ws.state, assistant.router.ws.journal)
            held = platforms.hold_key(a.dictation_key)
        except ImportError as exc:
            print('dictation off: %s' % exc, flush=True)
    print('VOICE LOOP ready: say "Эй, Джарвис"' + (' | hold %s to dictate' % a.dictation_key.upper() if held else ''),
          flush=True)
    while True:
        if held is not None and held():
            frames = []
            while held():
                frames.append(read())
            try:
                text = dictation.finish(np.concatenate(frames).astype(np.float32) / 32768)
                print('ДИКТОВКА:', len(text or ''), 'символов', flush=True)
            except Exception as exc:
                print('dictation error:', type(exc).__name__, str(exc)[:200], flush=True)
            wake.reset()
            continue
        if not speaker.interrupted:  # after an interruption the wake word was already heard
            chunk = read()
            scores = wake.predict(chunk)
            if max(scores.values()) < WAKE_THRESHOLD:
                continue
        speaker.interrupted = False
        beep()
        audio = record_phrase(read).astype(np.float32) / 32768
        wake.reset()
        text = stt_text(audio)
        print('ВЫ:', text, flush=True)
        try:
            if echo_claims(assistant.router.ws.state, text):
                assistant.handle_echo(audio)  # drill mode: the recording itself is the answer
            else:
                assistant.handle(text)
        except Exception as exc:
            print('voice error:', type(exc).__name__, str(exc)[:200], flush=True)
        # Dialogue mode: a follow-up within a few seconds needs no wake word ("стоп"/"хватит" ends it).
        for _ in range(FOLLOWUP_MAX):
            extra = followup_phrase(read)
            wake.reset()
            if extra is None:
                break
            audio = extra.astype(np.float32) / 32768
            text = stt_text(audio)
            print('ВЫ (дальше):', text, flush=True)
            if STOP_WORDS.match(text.strip().lower()) or len(text.strip()) < 2:
                print('(диалог завершён)' if len(text.strip()) >= 2 else '(только шум)', flush=True)
                break
            try:
                if echo_claims(assistant.router.ws.state, text):
                    assistant.handle_echo(audio)
                else:
                    assistant.handle(text)
            except Exception as exc:
                print('voice error:', type(exc).__name__, str(exc)[:200], flush=True)
                break


if __name__ == '__main__':
    main()
