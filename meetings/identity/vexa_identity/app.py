"""Every route of the service, in order: `create_app` is the route table and nothing else.

Each line brings one folder's doors. The order is the order routes are matched in, so a fixed path stays
above the `{id}` path that would swallow it. Who may call a route is decided by the check it takes from
`callers`: the operator (`X-Admin-API-Key`), a person (`X-API-Key`, or a worker acting for them), or
another service of the deployment (`X-Internal-Secret`, refused when none is configured).
"""
from fastapi import FastAPI

from vexa_identity import logs
from vexa_identity.accounts import internal_doors, key_doors, sessions, user_doors, users
from vexa_identity.accounts.keys import mint_key
from vexa_identity.bot_limits import doors as bot_doors
from vexa_identity.callers.person_key import get_current_person, get_current_person_for_update
from vexa_identity.deployment_settings import doors as deployment_settings
from vexa_identity.membership import doors as membership_doors, principals, workspace_registry
from vexa_identity.people.load import load_user
from vexa_identity.person import (calendar_doors, model_doors, participant_audio_doors, settings_doors,
                                  transcription_doors, webhook_doors)
from vexa_identity.person.photo import doors as photo_doors
from vexa_identity.person.profile import doors as profile_doors
from vexa_identity.signin import admission, connect, doors as signin_doors, links
from vexa_identity.validation import doors as validation_doors


def create_app() -> FastAPI:
    """The whole service: one middleware, the liveness probe, then every folder's routes."""
    app = FastAPI(title="Vexa Admin API")
    # The only middleware, so it wraps every route: reads or mints X-Trace-Id and logs the request.
    app.add_middleware(logs.TraceMiddleware)

    @app.get("/health")
    async def health():
        # Liveness only: the process is up. It never touches the database.
        return {"status": "ok", "service": "admin-api"}

    # --- the operator ---
    app.include_router(user_doors.router)             # /admin/users…
    app.include_router(key_doors.router)              # /admin/users/{id}/tokens, /admin/tokens/{id}
    app.include_router(bot_doors.router)              # …/bot-limits/raise, /internal/users/{id}/bot-context, …/model-config

    # --- a person ---
    app.include_router(webhook_doors.router)          # /user/webhook
    app.include_router(participant_audio_doors.router)    # /user/participant-audio
    app.include_router(calendar_doors.router)         # /user/calendars…, /user/calendar, /internal/calendar-configs
    app.include_router(model_doors.router)            # /user/models, /admin/users/{id}/models
    app.include_router(transcription_doors.router)    # /user/transcription
    # /user/settings, /user/notifications, /user/workspace-regime, /.well-known/mcp-tools.json
    app.include_router(settings_doors.build_router(get_current_person, get_current_person_for_update))
    app.include_router(workspace_registry.build_router())                    # /internal/registry/…
    app.include_router(photo_doors.build_router(get_current_person))         # /user/photo, /internal/users/{id}/photo…
    # /user/profile…, /user/company-verification…, /user/directory/profiles…, /internal/profiles/{handle}…
    app.include_router(profile_doors.build_router(get_current_person, get_current_person_for_update))
    profile_doors.gate(app)

    # --- other services of the deployment ---
    app.include_router(validation_doors.router)       # /internal/validate
    app.include_router(links.router)                  # /internal/ and /admin/: signin-links/redeem, rate/take
    app.include_router(principals.build_router())     # /internal/principals…
    app.include_router(sessions.build_router())       # /internal/sessions
    app.include_router(signin_doors.router)           # /internal/instance, admission, the administrator claim, provider-subject
    # Open by design: the ID token in the request is the proof, and the route checks it.
    app.include_router(connect.build_router(find_or_create=users.find_or_create,
                                            admission=admission.admit, load_user=load_user,
                                            mint_key=mint_key))              # /connect
    app.include_router(internal_doors.router)         # /internal/users, /internal/users/by-email/{email}, …/email, …
    app.include_router(membership_doors.router)       # /internal/users/{id}/memberships…
    app.include_router(settings_doors.router)         # /internal/users/{id}/settings, /internal/presence, the import
    app.include_router(deployment_settings.router)    # /internal/settings/{key}

    @app.get("/")
    async def root():
        return {"message": "Vexa Admin API"}

    return app
