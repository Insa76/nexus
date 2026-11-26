import type {
  NexusPresenceStateModel,
} from "./types";

export type CognitiveCycleStatus =
  | "active"
  | "completed"
  | "failed";

export type CognitiveCycleEvent = {
  id: string;
  type: string;
  timestamp: string;
  message?: string;
  data?: unknown;
};

export type CognitiveCycle = {
  id: string;
  startedAt: string;
  endedAt?: string;
  request?: CognitiveCycleEvent;
  events: CognitiveCycleEvent[];
  status: CognitiveCycleStatus;
  eventCount: number;
};

function getCycleStatus(
  events: CognitiveCycleEvent[],
): CognitiveCycleStatus {
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const type = events[index].type;

    if (
      type === "failed" ||
      type === "verification_failure" ||
      type === "error"
    ) {
      return "failed";
    }

    if (type === "completed" || type === "episode") {
      return "completed";
    }

    // idle y needs_confirmation no cierran un ciclo cognitivo.
  }

  return "active";
}

function createCycle(
  events: CognitiveCycleEvent[],
): CognitiveCycle | null {
  if (events.length === 0) {
    return null;
  }

  const request = events.find(
    (event) => event.type === "user_request",
  );

  const startedAt =
    request?.timestamp ??
    events[0].timestamp;

  const status = getCycleStatus(events);
  const terminalEvent = [...events].reverse().find(
    (event) =>
      event.type === "completed" ||
      event.type === "episode" ||
      event.type === "failed" ||
      event.type === "verification_failure" ||
      event.type === "error",
  );

  return {
    id: request?.id ?? events[0].id,
    startedAt,
    endedAt:
      status === "active"
        ? undefined
        : terminalEvent?.timestamp,
    request,
    events,
    status,
    eventCount: events.length,
  };
}

export function buildCycleHistory(
  presence: NexusPresenceStateModel,
): CognitiveCycle[] {
  const sourceEvents = presence.events;

  if (sourceEvents.length === 0) {
    return [];
  }

  const cycles: CognitiveCycle[] = [];
  let currentEvents: CognitiveCycleEvent[] = [];

  for (const event of sourceEvents) {
    const normalizedEvent: CognitiveCycleEvent = {
      id: event.id,
      type: event.type,
      timestamp: event.timestamp,
      message: event.message,
      data: event.data,
    };

    if (
      normalizedEvent.type === "user_request" &&
      currentEvents.length > 0
    ) {
      const previousCycle = createCycle(
        currentEvents,
      );

      if (previousCycle) {
        cycles.push(previousCycle);
      }

      currentEvents = [];
    }

    currentEvents.push(normalizedEvent);
  }

  const lastCycle = createCycle(
    currentEvents,
  );

  if (lastCycle) {
    cycles.push(lastCycle);
  }

  return cycles;
}

export function getCurrentCycle(
  presence: NexusPresenceStateModel,
): CognitiveCycle | null {
  const cycles = buildCycleHistory(presence);

  return cycles.length > 0
    ? cycles[cycles.length - 1]
    : null;
}

export function getHistoricalCycles(
  presence: NexusPresenceStateModel,
): CognitiveCycle[] {
  const cycles = buildCycleHistory(presence);

  if (cycles.length <= 1) {
    return [];
  }

  return cycles.slice(0, -1);
}
