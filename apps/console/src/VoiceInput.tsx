import { useEffect, useRef, useState } from "react";

type SpeechRecognitionResultLike = {
  isFinal: boolean;
  [index: number]: {
    transcript: string;
  };
};

type SpeechRecognitionEventLike = {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResultLike>;
};

type SpeechRecognitionLike = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};

type SpeechRecognitionConstructor = new () => SpeechRecognitionLike;

type SpeechWindow = Window & {
  SpeechRecognition?: SpeechRecognitionConstructor;
  webkitSpeechRecognition?: SpeechRecognitionConstructor;
};

type VoiceInputProps = {
  disabled?: boolean;
  onTranscript: (text: string) => void;
  onStatus: (message: string) => void;
};

export default function VoiceInput({
  disabled = false,
  onTranscript,
  onStatus,
}: VoiceInputProps) {
  const [listening, setListening] = useState(false);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
      recognitionRef.current = null;
    };
  }, []);

  function stopListening() {
    recognitionRef.current?.stop();
    setListening(false);
  }

  function startListening() {
    const speechWindow = window as SpeechWindow;
    const Recognition =
      speechWindow.SpeechRecognition ??
      speechWindow.webkitSpeechRecognition;

    if (!Recognition) {
      onStatus(
        "Este entorno no ofrece reconocimiento de voz. Podés escribir la instrucción.",
      );
      return;
    }

    try {
      const recognition = new Recognition();

      recognition.lang = "es-AR";
      recognition.continuous = false;
      recognition.interimResults = true;

      recognition.onresult = (event) => {
        let finalText = "";
        let interimText = "";

        for (
          let index = event.resultIndex;
          index < event.results.length;
          index += 1
        ) {
          const result = event.results[index];
          const transcript = result[0]?.transcript ?? "";

          if (result.isFinal) {
            finalText += transcript;
          } else {
            interimText += transcript;
          }
        }

        if (finalText.trim()) {
          onTranscript(finalText.trim());
          onStatus(
            "Texto reconocido. Revisalo y presioná enviar para ejecutar la instrucción.",
          );
        } else if (interimText.trim()) {
          onStatus(`Escuchando: ${interimText.trim()}`);
        }
      };

      recognition.onerror = (event) => {
        const messages: Record<string, string> = {
          "not-allowed":
            "No se concedió permiso para utilizar el micrófono.",
          "service-not-allowed":
            "El servicio de reconocimiento de voz no está permitido.",
          "no-speech":
            "No se detectó voz. Podés volver a intentarlo.",
          network:
            "El servicio de reconocimiento no está disponible. Revisá la conexión.",
          "audio-capture":
            "No se pudo acceder al micrófono.",
          aborted:
            "El reconocimiento de voz fue interrumpido.",
        };

        onStatus(
          messages[event.error] ??
            `Error de reconocimiento de voz: ${event.error}`,
        );
      };

      recognition.onend = () => {
        setListening(false);

        if (recognitionRef.current === recognition) {
          recognitionRef.current = null;
        }
      };

      recognitionRef.current = recognition;
      setListening(true);

      onStatus(
        "Micrófono activo. El reconocimiento utiliza el servicio de voz del navegador y puede procesar audio fuera del equipo.",
      );

      recognition.start();
    } catch (error) {
      recognitionRef.current = null;
      setListening(false);

      onStatus(
        error instanceof Error
          ? `No se pudo iniciar el micrófono: ${error.message}`
          : "No se pudo iniciar el reconocimiento de voz.",
      );
    }
  }

  function toggleListening() {
    if (listening) {
      stopListening();
      onStatus("Reconocimiento de voz detenido.");
      return;
    }

    startListening();
  }

  return (
    <button
      type="button"
      className="assistant-mic"
      onClick={toggleListening}
      disabled={disabled}
      aria-label={
        listening ? "Detener reconocimiento de voz" : "Dictar instrucción"
      }
      aria-pressed={listening}
      title="Dictar en español. El reconocimiento puede requerir Internet."
    >
      {listening ? "DETENER" : "MIC"}
    </button>
  );
}