"""The allow-list in force now: what the deployment set plus what the administrator typed."""
from sqlalchemy.ext.asyncio import AsyncSession

from vexa_identity import allow_list
from vexa_identity.deployment_settings.settings import read_platform_setting


async def effective_allow(db: AsyncSession) -> list:
    """The sign-in allow-list in force: VEXA_SIGNIN_ALLOW plus the admin-edited `signin` row."""
    env_valid, _ = allow_list.env_entries()
    return allow_list.effective(
        env_valid,
        (await read_platform_setting(allow_list.SETTING_KEY, db)).get(
            allow_list.SETTING_FIELD, ""))
