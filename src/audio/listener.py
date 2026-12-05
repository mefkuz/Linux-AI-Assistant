import speech_recognition as sr
import logging
import contextlib
import os
import sys
from src.core.i18n import tr

logger = logging.getLogger(__name__)


class _RecordingCancelled(Exception):
    pass


class _CancellableStream:
    def __init__(self, stream, event):
        self.stream = stream
        self.event = event

    def read(self, *args, **kwargs):
        if self.event.is_set():
            raise _RecordingCancelled()
        data = self.stream.read(*args, **kwargs)
        if self.event.is_set():
            raise _RecordingCancelled()
        return data

    def __getattr__(self, name):
        return getattr(self.stream, name)

@contextlib.contextmanager
def suppress_c_stderr():
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        old_stderr = os.dup(2)
        sys.stderr.flush()
        os.dup2(devnull, 2)
        os.close(devnull)
    except Exception:
        yield
        return
    try:
        yield
    finally:
        sys.stderr.flush()
        os.dup2(old_stderr, 2)
        os.close(old_stderr)

class AudioListener:
    def __init__(self, settings=None):
        self.recognizer = sr.Recognizer()
        self.settings = settings
        self.last_error = None
        self.recognizer.operation_timeout = 15

    def listen_and_transcribe(self, cancel_event=None, status_callback=None, *, unlimited=False):
        """
        Mikrofondan ses alır ve metne çevirir.
        """
        language     = "tr-TR"
        timeout      = 5
        phrase_limit = 30   # Maks. konuşma süresi (sn)
        pause_thresh = 1.5  # Sessizlik süresi — bunu artırırsanız erken kesilmez
        self.last_error = None

        def check_cancelled():
            if cancel_event is not None and cancel_event.is_set():
                raise _RecordingCancelled()

        if self.settings:
            language     = self.settings.get("language", "tr-TR")
            timeout      = self.settings.get("overlay_timeout_seconds", 5)
            phrase_limit = self.settings.get("phrase_time_limit", 30)
            pause_thresh = self.settings.get("pause_threshold", 1.5)

        if unlimited:
            phrase_limit = None

        # Sessizlik süresi ayarı (varsayılan 0.8s — çok kısa)
        self.recognizer.pause_threshold      = pause_thresh
        self.recognizer.non_speaking_duration = min(pause_thresh, 0.8)

        try:
            check_cancelled()
            with suppress_c_stderr():
                mic = sr.Microphone()
                
            with mic as source:
                if cancel_event is not None:
                    source.stream = _CancellableStream(source.stream, cancel_event)
                logger.info("Ortam gürültüsü kalibre ediliyor...")
                self.recognizer.adjust_for_ambient_noise(source, duration=0.4)
                logger.info(f"Dinleniyor... (dil={language}, timeout={timeout}s)")
                if status_callback:
                    status_callback("listening")

                audio = self.recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
                logger.info("Ses alındı, işleniyor...")

            # Release the microphone before the network recognition request.
            check_cancelled()
            if status_callback:
                status_callback("transcribing")
            if unlimited:
                return self._transcribe_long_audio(audio, language, check_cancelled)
            text = self.recognizer.recognize_google(audio, language=language)
            check_cancelled()
            return text

        except _RecordingCancelled:
            return None
        except sr.WaitTimeoutError:
            self.last_error = tr("Ses algılanamadı. Tekrar deneyebilirsin.")
            logger.warning("Ses algılanmadı (Zaman aşımı).")
            return None
        except sr.UnknownValueError:
            self.last_error = tr("Ses anlaşılamadı. Tekrar deneyebilir veya yanıtını yazabilirsin.")
            logger.warning("Söylenen anlaşılamadı.")
            return None
        except sr.RequestError as e:
            self.last_error = tr("Ses tanıma servisine ulaşılamadı. Yanıtını yazarak gönderebilirsin.")
            logger.error(f"STT Servisine ulaşılamadı: {e}")
            return None
        except Exception as e:
            self.last_error = tr("Mikrofon kullanılamadı. Yanıtını yazarak gönderebilirsin.")
            logger.exception("Dinleme sırasında beklenmeyen hata.")
            return None


    def _transcribe_long_audio(self, audio, language, check_cancelled):
        """Bound each recognition request, not the length of the recording."""
        length_ms = len(audio.frame_data) * 1000 // (audio.sample_rate * audio.sample_width)
        stage_ms = 25000
        if length_ms <= stage_ms:
            result = self.recognizer.recognize_google(audio, language=language)
            check_cancelled()
            return result
        chunks = []
        cursor = 0
        while cursor < length_ms:
            check_cancelled()
            end = min(length_ms, cursor + stage_ms)
            if end < length_ms:
                end = _quiet_split(audio, end)
            segment = audio.get_segment(cursor, None if end >= length_ms else end)
            try:
                text = self.recognizer.recognize_google(segment, language=language).strip()
                if text:
                    chunks.append(text)
            except sr.UnknownValueError:
                # Isolated silent segments must not discard the rest.
                pass
            check_cancelled()
            cursor = end
        if not chunks:
            raise sr.UnknownValueError()
        return " ".join(chunks)


def _quiet_split(audio, near_ms):
    """Prefer a quiet boundary in the last 1.2 s of a request."""
    if audio.sample_width != 2:
        return near_ms
    from array import array
    width = audio.sample_width
    def volume(mid):
        start = (mid - 30) * audio.sample_rate // 1000 * width
        end = (mid + 30) * audio.sample_rate // 1000 * width
        samples = array("h", audio.frame_data[start:end])
        if sys.byteorder != "little":
            samples.byteswap()
        return sum(abs(sample) for sample in samples)
    candidates = range(near_ms - 1200, near_ms, 60)
    best = min(candidates, key=volume)
    return best if volume(best) < volume(near_ms) else near_ms
