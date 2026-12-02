"""JARVIS-style voice: Piper 'Denis' (CC0 dataset) + audio processing. No voice cloning.

The character comes from processing a licensed synthetic voice (lower pitch, presence,
compression, small room, digital sheen), not from imitating any real person's recordings.
"""
from __future__ import annotations
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import wave
import numpy as np
from . import platforms
from . import voice_dsp
from .voice_dsp import RATE, STYLES, to_wav  # noqa: F401
from .session import Denied
try:  # the Piper engine is part of the Windows tree; the Mac port falls back to `say`
    from ..piper_voice import PiperVoice
    from ..process_tree import run_tree
except ModuleNotFoundError:
    PiperVoice = run_tree = None


WORKER = Path(__file__).resolve().parents[1] / 'piper_worker.py'


def _mac_say(text):
    """Offline macOS fallback: the built-in Milena voice through `say`, resampled to 16 kHz."""
    aac = Path(tempfile.mkstemp(suffix='.aac')[1])
    wav = Path(tempfile.mkstemp(suffix='.wav')[1])
    try:
        p = subprocess.run(['say', '-v', 'Milena', '-o', str(aac), text],
                           capture_output=True, timeout=30)
        if p.returncode:  # Milena missing: the default system voice still speaks
            p = subprocess.run(['say', '-o', str(aac), text], capture_output=True, timeout=30)
        if p.returncode:
            raise Denied('macOS say failed')
        c = subprocess.run(['afconvert', '-f', 'WAVE', '-d', 'LEI16@16000', str(aac), str(wav)],
                           capture_output=True, timeout=30)
        if c.returncode:
            raise Denied('afconvert failed')
        with wave.open(str(wav), 'rb') as w:
            return np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float64) / 32768.0
    finally:
        aac.unlink(missing_ok=True)
        wav.unlink(missing_ok=True)


def synthesize(text):
    """Raw Denis PCM16 @16 kHz through the existing verified Piper worker (Job Object limits).
    The Mac port has no Piper engine: the built-in macOS voice is the offline fallback."""
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 500:
        raise Denied('Speech text must be 1..500 characters')
    root = PiperVoice(None).model() if PiperVoice else None
    if root is None:
        if platforms.IS_MACOS:
            return _mac_say(text)
        raise Denied('Piper voice not installed')
    result = run_tree([sys.executable, '-I', str(WORKER), str(root)],
                      json.dumps({'text': text}, ensure_ascii=False).encode('utf-8'), 60, label='Piper synthesis')
    if result.returncode or len(result.stdout) > 4_000_000:
        raise Denied('Piper synthesis failed')
    with wave.open(io.BytesIO(result.stdout), 'rb') as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float64) / 32768.0


def style(x, name):
    try:
        return voice_dsp.style(x, name)
    except ValueError as exc:
        raise Denied(str(exc)) from None


def speak_wav(text, name='hologram'):
    return to_wav(style(synthesize(text), name))
