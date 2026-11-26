
from __future__ import annotations

import asyncio

from bootstrap.assistant_services import AssistantServices


class AssistantServicesLifecycle:
    """
    Controls the lifecycle of Assistant Layer services.

    The scheduler remains alive even when there are no pending
    reminders, allowing new schedules to be registered at runtime.
    """

    def __init__(self, services: AssistantServices) -> None:
        self.services = services
        self.running = False
        self._scheduler_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        """Restore pending schedules and start the persistent scheduler."""

        if self.running:
            if (
                self._scheduler_task is not None
                and not self._scheduler_task.done()
            ):
                return

            self.running = False
            self._scheduler_task = None

        self.services.reminder_scheduler.reconcile()

        self.running = True

        try:
            self._scheduler_task = asyncio.create_task(
                self.services.scheduler.start(keep_alive=True),
                name="nexus-assistant-scheduler",
            )

            # Allow the scheduler to initialize on its owning event loop.
            await asyncio.sleep(0)

            if self._scheduler_task.done():
                await self._scheduler_task
                raise RuntimeError(
                    "El Scheduler finalizó inesperadamente durante el inicio."
                )

        except BaseException:
            self.running = False
            self._scheduler_task = None
            raise

    async def stop(self) -> None:
        """Stop the scheduler and wait for its background task."""

        task = self._scheduler_task

        if not self.running and task is None:
            return

        self.running = False

        try:
            await self.services.scheduler.stop()

            if task is not None:
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        finally:
            self._scheduler_task = None

    async def restart(self) -> None:
        """Restart the assistant services."""

        await self.stop()
        await self.start()
