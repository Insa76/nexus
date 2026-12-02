from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


def main() -> int:
    try:
        import sounddevice as sd
        from vosk import Model
        from electron.voice_listener import download_model, is_valid_model, model_directory, select_input_device

        model_path: Path = model_directory()
        downloaded = False
        if not is_valid_model(model_path):
            if not download_model(model_path):
                raise RuntimeError("La descarga del modelo de voz fue cancelada o no se completó.")
            downloaded = True
        if not is_valid_model(model_path):
            raise RuntimeError(f"El modelo Vosk no es válido: {model_path}")

        # Cargar el modelo nativo valida que sus archivos y biblioteca binaria sean utilizables.
        model = Model(str(model_path))
        del model

        devices: list[dict[str, Any]] = []
        try:
            devices = [dict(item) for item in sd.query_devices()]
        except Exception as exc:
            raise RuntimeError(f"No se pudo consultar el subsistema de audio: {exc}") from exc
        input_devices = [
            item for item in devices
            if int(item.get("max_input_channels", 0)) > 0
        ]
        microphone: dict[str, Any] | None = None
        microphone_error: str | None = None
        try:
            index, sample_rate, name = select_input_device(sd)
            microphone = {"index": index, "sample_rate": sample_rate, "name": name}
        except Exception as exc:
            microphone_error = str(exc)

        result = {
            "vosk_import": "ok",
            "sounddevice_import": "ok",
            "model_path": str(model_path),
            "model_valid": True,
            "model_downloaded_now": downloaded,
            "model_load": "ok",
            "input_device_count": len(input_devices),
            "selected_microphone": microphone,
            "microphone_error": microphone_error,
        }
        print("VOICE CHECK PASSED" if microphone else "VOICE MODEL READY; MICROPHONE NEEDS ATTENTION")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if microphone else 3
    except Exception as exc:
        print(f"VOICE CHECK FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
