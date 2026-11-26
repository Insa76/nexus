
import asyncio

from datetime import datetime, timedelta, timezone

import pytest

from bootstrap.assistant_services import build_assistant_services
from bootstrap.assistant_services_lifecycle import AssistantServicesLifecycle


@pytest.mark.asyncio
async def test_scheduler_accepts_reminders_after_empty_startup(tmp_path):
    services = build_assistant_services(
        reminder_db_path=tmp_path / "reminders.db",
    )

    lifecycle = AssistantServicesLifecycle(services)
    triggered = asyncio.Event()

    async def callback():
        triggered.set()

    try:
        await lifecycle.start()

        services.scheduler.register_at(
            name="late-reminder",
            execute_at=datetime.now(timezone.utc)
            + timedelta(milliseconds=50),
            callback=callback,
        )

        await asyncio.wait_for(
            triggered.wait(),
            timeout=2,
        )

    finally:
        await lifecycle.stop()
