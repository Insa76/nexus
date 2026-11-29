from __future__ import annotations

import re
import unicodedata
from typing import Any

from planner.intent import Intent
from planner.intent_provider import IntentProvider
from planner.ollama_intent_provider import OllamaIntentProvider
from planner.rule_intent_provider import RuleIntentProvider


class HybridIntentProvider(IntentProvider):
    """
    Provider híbrido de interpretación.

    Primero intenta resolver la intención mediante
    reglas deterministas.

    Si las reglas no reconocen la solicitud,
    utiliza Ollama como fallback.

    También permite interpretar solicitudes compuestas
    como:

        "Capturá la pantalla y después inspeccionala"

    generando una Intent principal con una secuencia
    de sub-intenciones.
    """

    def __init__(
        self,
        rule_provider: RuleIntentProvider,
        ollama_provider: OllamaIntentProvider,
    ) -> None:

        self._rule_provider = rule_provider

        self._ollama_provider = ollama_provider

    async def recognize(
        self,
        text: str,
        capabilities: list[dict[str, Any]] | None = None,
        context: dict[str, Any] | None = None,
    ) -> Intent:

                #
        # Saludos simples: no deben activar herramientas.
        #

        normalized = re.sub(
            r"[¿?¡!.,;:]+",
            "",
            text.lower().strip(),
        )
        normalized = "".join(
            character
            for character in unicodedata.normalize("NFKD", normalized)
            if not unicodedata.combining(character)
        )

        # Las preguntas sobre la identidad y las funciones de NEXUS son
        # solicitudes conversacionales válidas, no acciones del sistema.
        # Se resuelven de forma determinista para evitar que el prompt de
        # selección de herramientas las clasifique como system.unknown.
        about_nexus_patterns = (
            r"\bquien\s+(?:sos|eres)\b",
            r"\bque\s+(?:podes|puedes)\s+hacer(?:\s+(?:vos|como\s+asistente|como\s+nexus))?$",
            r"\bpara\s+que\s+servis\b",
            r"\bque\s+es\s+nexus\b",
            r"\bcomo\s+funcionas\b",
            r"\bpresentate\b",
            r"\bcontame\s+(?:sobre|de)\s+vos\b",
            r"\bque\s+funciones\s+tenes\b",
        )

        if any(
            re.search(pattern, normalized, re.IGNORECASE)
            for pattern in about_nexus_patterns
        ):
            return Intent(
                action="system.about_nexus",
                confidence=1.0,
                parameters={"conversation_kind": "about"},
                original_text=text,
            )

        # Una instrucción explícita de salida pertenece al circuito
        # conversacional, incluso si está precedida por un saludo. No debe
        # quedar absorbida por las reglas deterministas de greeting/status.
        exact_response_directive = re.match(
            r"^(?:(?:hola|buenas|hey)(?:\s+nexus)?[.! ]+)?"
            r"(?:responde|contesta)\s+(?:unicamente|solamente|solo)\b",
            normalized,
        )
        if exact_response_directive:
            return Intent(
                action="conversation.respond",
                confidence=1.0,
                parameters={"conversation_kind": "explicit_output"},
                original_text=text,
            )

        # Los saludos se reconocen únicamente cuando constituyen el mensaje
        # completo. Un saludo seguido de otra instrucción no es un saludo.
        greeting_patterns = (
            r"^(?:hola|buenas|buen dia|buenos dias|buenas tardes|buenas noches|hey|que tal)(?:\s+nexus)?$",
        )
        status_patterns = (
            r"\b(?:estas|esta)\s+(?:operativo|operativa|activo|activa|funcionando|disponible|en linea)\b",
            r"\b(?:segu[ií]s|sigues)\s+(?:ahi|activo|activa|funcionando)\b",
            r"\b(?:me\s+)?(?:escuchas|escuchas\s+bien|oyes)\b",
            r"\b(?:todo\s+bien|estas\s+listo|estas\s+preparado)\b",
        )

        if any(re.search(pattern, normalized, re.IGNORECASE) for pattern in status_patterns):
            return Intent(
                action="system.about_nexus",
                confidence=1.0,
                parameters={"conversation_kind": "status"},
                original_text=text,
            )

        if any(re.search(pattern, normalized, re.IGNORECASE) for pattern in greeting_patterns):
            return Intent(
                action="system.about_nexus",
                confidence=1.0,
                parameters={"conversation_kind": "greeting"},
                original_text=text,
            )

        #
        # Primero comprobamos si la solicitud contiene
        # una secuencia explícita de acciones.
        #

        parts = self._split_compound_request(
            text
        )

        # Antes de separar por la conjunción "y", damos prioridad a una
        # intención determinista reconocida sobre la solicitud completa.
        # Así, expresiones como "fecha y hora actual" no se dividen en dos
        # fragmentos incompletos y no terminan innecesariamente en Ollama.
        if len(parts) > 1:
            whole_intent = await self._rule_provider.recognize(
                text,
                capabilities,
                context,
            )
            if whole_intent.action != "system.unknown":
                return whole_intent

        #
        # Solicitud simple.
        #

        if len(parts) == 1:

            return await self._recognize_single(
                parts[0],
                capabilities,
                context,
            )

        #
        # Solicitud compuesta.
        #

        sub_intents: list[Intent] = []

        for part in parts:

            intent = await self._recognize_single(
                part,
                capabilities,
                context,
            )

            #
            # Si una parte no pudo resolverse,
            # no construimos una secuencia parcial.
            #

            if intent.action == "system.unknown":

                #
                # Intentamos interpretar la solicitud
                # completa mediante Ollama.
                #

                return await self._ollama_provider.recognize(
                    text,
                    capabilities,
                    context,
                )

            sub_intents.append(
                intent
            )

        #
        # La Intent principal conserva el texto original
        # y contiene la secuencia que deberá convertir
        # el Planner en pasos.
        #

        first = sub_intents[0]

        return Intent(
            action=first.action,
            confidence=min(
                intent.confidence
                for intent in sub_intents
            ),
            parameters=first.parameters.copy(),
            original_text=text,
            sub_intents=sub_intents,
        )

    async def _recognize_single(
        self,
        text: str,
        capabilities: list[dict[str, Any]] | None,
        context: dict[str, Any] | None,
    ) -> Intent:
        """
        Resuelve una única parte de una solicitud.
        """

        intent = await self._rule_provider.recognize(
            text,
            capabilities,
            context,
        )

        if intent.action != "system.unknown":

            return intent

        return await self._ollama_provider.recognize(
            text,
            capabilities,
            context,
        )

    @staticmethod
    def _split_compound_request(
        text: str,
    ) -> list[str]:
        """
        Divide solicitudes que expresan una secuencia
        explícita de acciones.

        Ejemplos:

            "capturá la pantalla y después inspeccionala"

        se convierte en:

            [
                "capturá la pantalla",
                "inspeccionala",
            ]

        También reconoce conectores como:

            "y luego"
            "y después"
            "y a continuación"
            "y"

        El split solamente se realiza cuando el conector
        aparece entre fragmentos con contenido.
        """

        normalized = text.strip()

        if not normalized:

            return [normalized]

        parts = re.split(
            r"\s+\b(?:y\s+(?:después|luego|a\s+continuación)|y)\b\s+",
            normalized,
            flags=re.IGNORECASE,
        )

        return [
            part.strip()
            for part in parts
            if part.strip()
        ]
