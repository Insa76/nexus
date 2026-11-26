from __future__ import annotations

import audioop
import json
import os
import queue
import shutil
import sys
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any


MODEL_NAME = "vosk-model-small-es-0.42"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
MAX_DOWNLOAD_BYTES = 120 * 1024 * 1024
MAX_EXTRACTED_BYTES = 500 * 1024 * 1024
SAMPLE_RATE = 16000
BLOCK_SIZE = 8000

STOP_EVENT = threading.Event()
AUDIO_QUEUE: queue.Queue[bytes] = queue.Queue(maxsize=128)


def emit(event_type: str, **payload: Any) -> None:
    message = {"type": event_type, **payload}
    try:
        sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except (BrokenPipeError, OSError):
        STOP_EVENT.set()


def log(message: str) -> None:
    print(f"[NEXUS VOICE] {message}", file=sys.stderr, flush=True)


def read_stop_command() -> None:
    """Escucha STOP desde el inicio, incluso durante descarga/carga del modelo."""
    try:
        for line in sys.stdin:
            if line.strip().lower() in {"stop", "quit", "exit"}:
                STOP_EVENT.set()
                return
    except (OSError, ValueError):
        pass
    finally:
        # EOF significa que el proceso padre cerró su canal de control.
        STOP_EVENT.set()


def model_directory() -> Path:
    configured = os.environ.get("NEXUS_VOSK_MODEL_DIR")
    if configured:
        return Path(configured).expanduser().resolve()

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "NEXUS" / "models" / MODEL_NAME

    return Path.home() / ".nexus" / "models" / MODEL_NAME


def is_valid_model(path: Path) -> bool:
    """Valida los archivos esenciales de modelos Vosk grandes y pequeños."""
    required = (
        path / "am" / "final.mdl",
        path / "conf" / "model.conf",
    )

    graph_dir = path / "graph"
    graph_valid = (
        (graph_dir / "HCLG.fst").is_file()
        or (
            (graph_dir / "HCLr.fst").is_file()
            and (graph_dir / "Gr.fst").is_file()
        )
    )

    return all(item.is_file() for item in required) and graph_valid


def download_model(destination: Path) -> bool:
    """Descarga y extrae el modelo con límites y comprobación de rutas."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    emit("status", state="downloading", message="Descargando el modelo español de voz (solo la primera vez)...")

    with tempfile.TemporaryDirectory(prefix="nexus-vosk-") as temporary_dir:
        temporary = Path(temporary_dir)
        archive_path = temporary / f"{MODEL_NAME}.zip"
        extracted_dir = temporary / "extracted"
        extracted_dir.mkdir()

        request = urllib.request.Request(
            MODEL_URL,
            headers={"User-Agent": "NEXUS-Local-Voice/1.0"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response, archive_path.open("wb") as output:
                content_length = response.headers.get("Content-Length")
                if content_length and int(content_length) > MAX_DOWNLOAD_BYTES:
                    raise RuntimeError("El archivo del modelo supera el tamaño permitido.")

                total = 0
                while not STOP_EVENT.is_set():
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise RuntimeError("La descarga del modelo superó el tamaño permitido.")
                    output.write(chunk)

            if STOP_EVENT.is_set():
                return False
            if not archive_path.is_file() or archive_path.stat().st_size == 0:
                raise RuntimeError("La descarga del modelo quedó vacía.")

            emit("status", state="loading", message="Preparando el modelo español de reconocimiento...")
            extracted_total = 0
            with zipfile.ZipFile(archive_path) as archive:
                members = archive.infolist()
                if len(members) > 20000:
                    raise RuntimeError("El archivo del modelo contiene demasiados elementos.")

                for member in members:
                    if STOP_EVENT.is_set():
                        return False
                    normalized = PurePosixPath(member.filename)
                    if normalized.is_absolute() or ".." in normalized.parts:
                        raise RuntimeError("El archivo del modelo contiene una ruta no permitida.")
                    extracted_total += member.file_size
                    if extracted_total > MAX_EXTRACTED_BYTES:
                        raise RuntimeError("El modelo descomprimido supera el tamaño permitido.")
                    target = (extracted_dir / Path(*normalized.parts)).resolve()
                    if extracted_dir.resolve() not in target.parents and target != extracted_dir.resolve():
                        raise RuntimeError("El archivo del modelo intenta salir del directorio temporal.")

                archive.extractall(extracted_dir)

            candidates = [path for path in extracted_dir.iterdir() if path.is_dir()]
            source = next((path for path in candidates if path.name == MODEL_NAME), None)
            if source is None and len(candidates) == 1:
                source = candidates[0]
            if source is None or not is_valid_model(source):
                raise RuntimeError("El paquete descargado no contiene un modelo Vosk español válido.")
            if STOP_EVENT.is_set():
                return False

            if destination.exists():
                shutil.rmtree(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
            return True

        except Exception:
            raise


def load_model() -> Any | None:
    from vosk import Model, SetLogLevel

    SetLogLevel(-1)
    path = model_directory()
    if not is_valid_model(path):
        if not download_model(path):
            return None

    if STOP_EVENT.is_set():
        return None

    emit("status", state="loading", message="Cargando el modelo de reconocimiento de voz...")
    # La inicialización nativa de Vosk no ofrece cancelación; STOP se registra
    # en paralelo y se atiende inmediatamente cuando Model() retorna.
    model = Model(str(path))
    if STOP_EVENT.is_set():
        return None
    return model


def select_input_device(sd: Any) -> tuple[int, int, str]:
    """Selecciona una entrada real y una frecuencia admitida por PortAudio."""
    configured = os.environ.get("NEXUS_VOICE_INPUT_DEVICE", "").strip()
    devices = sd.query_devices()

    if configured:
        try:
            candidate_indexes = [int(configured)]
        except ValueError as exc:
            raise RuntimeError(
                "NEXUS_VOICE_INPUT_DEVICE debe contener el índice numérico del micrófono."
            ) from exc
    else:
        candidate_indexes = []
        try:
            default_input = int(sd.default.device[0])
        except (TypeError, ValueError, IndexError):
            default_input = -1
        if default_input >= 0:
            candidate_indexes.append(default_input)

        remaining = [
            int(device["index"])
            for device in devices
            if int(device.get("max_input_channels", 0)) > 0
            and int(device["index"]) not in candidate_indexes
            and not any(
                marker in str(device.get("name", "")).casefold()
                for marker in ("stereo mix", "mezcla estéreo", "line input", "línea de entrada", "linea de entrada")
            )
        ]
        remaining.sort(
            key=lambda index: (
                0 if any(
                    marker in str(devices[index].get("name", "")).casefold()
                    for marker in ("micrófono", "microfono", "microphone")
                ) else 1,
                index,
            )
        )
        candidate_indexes.extend(remaining)

    tested_rates = (48000, 44100, 16000, 8000)
    failures: list[str] = []
    for index in candidate_indexes:
        try:
            device = sd.query_devices(index)
            if int(device.get("max_input_channels", 0)) < 1:
                raise RuntimeError("el dispositivo no tiene canales de entrada")
            for rate in tested_rates:
                try:
                    sd.check_input_settings(
                        device=index,
                        channels=1,
                        samplerate=rate,
                        dtype="int16",
                    )
                    return index, rate, str(device.get("name", f"Dispositivo {index}"))
                except Exception:
                    continue
            failures.append(f"{index}: {device.get('name', 'dispositivo')} no admite las frecuencias probadas")
        except Exception as exc:
            failures.append(f"{index}: {exc}")

    if configured:
        detail = "; ".join(failures) or "índice inexistente o sin entrada"
        raise RuntimeError(f"El dispositivo de entrada {configured} no está disponible: {detail}")
    raise RuntimeError(
        "Windows no ofrece un micrófono de entrada compatible. "
        "Conectá un micrófono o configurá NEXUS_VOICE_INPUT_DEVICE. "
        + ("Detalles: " + "; ".join(failures) if failures else "")
    )


def build_audio_callback(input_rate: int):
    """Convierte audio PCM mono de la frecuencia nativa a 16 kHz para Vosk."""
    resampler_state = None

    def callback(indata: Any, frames: int, time_info: Any, status: Any) -> None:
        nonlocal resampler_state
        if status:
            log(f"Estado de captura: {status}")
        if STOP_EVENT.is_set():
            return

        audio = bytes(indata)
        if input_rate != SAMPLE_RATE:
            audio, resampler_state = audioop.ratecv(
                audio,
                2,  # PCM int16
                1,  # mono
                input_rate,
                SAMPLE_RATE,
                resampler_state,
            )
        if not audio:
            return

        try:
            AUDIO_QUEUE.put_nowait(audio)
        except queue.Full:
            try:
                AUDIO_QUEUE.get_nowait()
                AUDIO_QUEUE.put_nowait(audio)
            except (queue.Empty, queue.Full):
                pass

    return callback


def transcribe(model: Any) -> None:
    import sounddevice as sd
    from vosk import KaldiRecognizer

    device_index, input_rate, device_name = select_input_device(sd)
    callback = build_audio_callback(input_rate)
    block_size = max(256, int(input_rate * 0.1))

    log(
        f"Micrófono seleccionado: {device_name} "
        f"(índice {device_index}, {input_rate} Hz; remuestreo a {SAMPLE_RATE} Hz)"
    )
    recognizer = KaldiRecognizer(model, SAMPLE_RATE)
    recognizer.SetWords(False)
    completed_segments: list[str] = []

    emit(
        "status",
        state="listening",
        message=f"NEXUS está escuchando con {device_name}...",
    )

    with sd.RawInputStream(
        device=device_index,
        samplerate=input_rate,
        blocksize=block_size,
        dtype="int16",
        channels=1,
        callback=callback,
    ):
        while not STOP_EVENT.is_set():
            try:
                audio = AUDIO_QUEUE.get(timeout=0.2)
            except queue.Empty:
                continue

            if recognizer.AcceptWaveform(audio):
                try:
                    result = json.loads(recognizer.Result())
                except json.JSONDecodeError:
                    result = {}
                segment = str(result.get("text", "")).strip()
                if segment:
                    completed_segments.append(segment)
                    emit("partial", text=" ".join(completed_segments))
            else:
                try:
                    partial = json.loads(recognizer.PartialResult()).get("partial", "")
                except (json.JSONDecodeError, AttributeError):
                    partial = ""
                combined = " ".join(completed_segments + ([partial.strip()] if partial.strip() else []))
                if combined:
                    emit("partial", text=combined)

    emit("status", state="finalizing", message="Finalizando la transcripción...")
    try:
        final_result = json.loads(recognizer.FinalResult())
    except json.JSONDecodeError:
        final_result = {}
    final_segment = str(final_result.get("text", "")).strip()
    if final_segment:
        completed_segments.append(final_segment)

    emit("final", text=" ".join(completed_segments).strip())


def main() -> int:
    threading.Thread(target=read_stop_command, name="nexus-voice-stop-reader", daemon=True).start()

    try:
        if STOP_EVENT.is_set():
            emit("stopped", message="Reconocimiento de voz detenido.")
            return 0

        model = load_model()
        if model is None or STOP_EVENT.is_set():
            emit("stopped", message="Reconocimiento de voz detenido.")
            return 0

        transcribe(model)
        emit("stopped", message="Reconocimiento de voz detenido.")
        return 0

    except Exception as exc:
        log(f"Error: {exc}")
        emit("error", message=f"No se pudo completar el reconocimiento de voz: {exc}")
        emit("stopped", message="Reconocimiento de voz detenido.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
