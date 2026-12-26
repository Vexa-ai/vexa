"""The person's own settings, under /user/*.

Identity keeps and serves most of them. Webhook deliveries and calendar sync are served by meeting-api, which does
that work; their rows sit here because the person finds them under /user.
"""
from __future__ import annotations

from fastapi import FastAPI, Request

from vexa_gateway.forward import Forwarder
from vexa_gateway.routing.paths import path_segment
from vexa_gateway.routing.routes.meetings import MeetingApi


def register(app: FastAPI, forwarder: Forwarder, meeting_api: MeetingApi, identity_url: str) -> None:
    """Register every /user row."""

    # The webhook Vexa calls for this person. Identity masks the secret on every read.
    @app.put("/user/webhook")
    async def set_user_webhook(request: Request):
        return await forwarder.buffered("PUT", f"{identity_url}/user/webhook", request)

    @app.get("/user/webhook")
    async def get_user_webhook(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/webhook", request)

    # Where this person's bots send each participant's live sound. The secret is shown once, by the save.
    @app.put("/user/participant-audio")
    async def set_user_participant_audio(request: Request):
        return await forwarder.buffered("PUT", f"{identity_url}/user/participant-audio", request)

    @app.get("/user/participant-audio")
    async def get_user_participant_audio(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/participant-audio", request)

    @app.delete("/user/participant-audio")
    async def delete_user_participant_audio(request: Request):
        return await forwarder.buffered("DELETE", f"{identity_url}/user/participant-audio", request)

    # Settings and the workspace regime. The MCP's settings tools call back through these rows.
    @app.get("/user/settings")
    async def get_user_settings(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/settings", request)

    @app.put("/user/settings")
    async def set_user_setting(request: Request):
        return await forwarder.buffered("PUT", f"{identity_url}/user/settings", request)

    @app.get("/user/workspace-regime")
    async def get_user_workspace_regime(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/workspace-regime", request)

    @app.put("/user/workspace-regime")
    async def set_user_workspace_regime(request: Request):
        return await forwarder.buffered("PUT", f"{identity_url}/user/workspace-regime", request)

    # Photo and notifications: the person's own key only. A worker may suggest a photo, never set one.
    @app.get("/user/photo")
    async def get_user_photo(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/photo", request)

    @app.put("/user/photo")
    async def set_user_photo(request: Request):
        return await forwarder.buffered("PUT", f"{identity_url}/user/photo", request)

    @app.delete("/user/photo")
    async def delete_user_photo(request: Request):
        return await forwarder.buffered("DELETE", f"{identity_url}/user/photo", request)

    @app.get("/user/notifications")
    async def get_user_notifications(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/notifications", request)

    @app.put("/user/notifications")
    async def set_user_notifications(request: Request):
        return await forwarder.buffered("PUT", f"{identity_url}/user/notifications", request)

    # The public profile, the check that a person works at a company, and the directory. Identity refuses them
    # unless public profiles are switched on.
    @app.get("/user/profile")
    async def get_user_profile(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/profile", request)

    @app.put("/user/profile")
    async def set_user_profile(request: Request):
        return await forwarder.buffered("PUT", f"{identity_url}/user/profile", request)

    @app.post("/user/profile/withdraw")
    async def withdraw_user_profile(request: Request):
        return await forwarder.buffered("POST", f"{identity_url}/user/profile/withdraw", request)

    @app.post("/user/company-verification")
    async def start_company_verification(request: Request):
        return await forwarder.buffered("POST", f"{identity_url}/user/company-verification", request)

    @app.post("/user/company-verification/check")
    async def check_company_verification(request: Request):
        return await forwarder.buffered("POST", f"{identity_url}/user/company-verification/check", request)

    @app.get("/user/directory/profiles")
    async def search_directory_profiles(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/directory/profiles", request)

    @app.get("/user/directory/profiles/{handle}")
    async def read_directory_profile(handle: str, request: Request):
        segment, error = path_segment(handle)
        if error is not None:
            return error
        return await forwarder.buffered("GET", f"{identity_url}/user/directory/profiles/{segment}", request)

    # What became of each webhook delivery, as meeting-api recorded it.
    @app.get("/user/webhook/deliveries")
    async def get_user_webhook_deliveries(request: Request):
        return await meeting_api.forward(request)

    # Calendars. A calendar's address is a secret that Identity masks; the sync itself is meeting-api's.
    @app.get("/user/calendar/sync")
    async def get_user_calendar_sync(request: Request):
        return await meeting_api.forward(request)

    @app.post("/user/calendar/sync")
    async def run_user_calendar_sync(request: Request):
        return await meeting_api.forward(request)

    @app.put("/user/calendar")
    async def set_user_calendar(request: Request):
        return await forwarder.buffered("PUT", f"{identity_url}/user/calendar", request)

    @app.get("/user/calendar")
    async def get_user_calendar(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/calendar", request)

    @app.get("/user/calendars")
    async def list_user_calendars(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/calendars", request)

    @app.post("/user/calendars")
    async def create_user_calendar(request: Request):
        return await forwarder.buffered("POST", f"{identity_url}/user/calendars", request)

    @app.patch("/user/calendars/{calendar_id}")
    async def update_user_calendar(calendar_id: str, request: Request):
        segment, error = path_segment(calendar_id)
        if error is not None:
            return error
        return await forwarder.buffered("PATCH", f"{identity_url}/user/calendars/{segment}", request)

    @app.delete("/user/calendars/{calendar_id}")
    async def delete_user_calendar(calendar_id: str, request: Request):
        segment, error = path_segment(calendar_id)
        if error is not None:
            return error
        return await forwarder.buffered("DELETE", f"{identity_url}/user/calendars/{segment}", request)

    @app.get("/user/calendars/{calendar_id}/sync")
    async def get_calendar_connection_sync(calendar_id: str, request: Request):
        return await meeting_api.forward(request)

    @app.post("/user/calendars/{calendar_id}/sync")
    async def run_calendar_connection_sync(calendar_id: str, request: Request):
        return await meeting_api.forward(request)

    # Model and transcription settings. Secrets are masked on every read.
    @app.put("/user/models")
    async def set_user_models(request: Request):
        return await forwarder.buffered("PUT", f"{identity_url}/user/models", request)

    @app.get("/user/models")
    async def get_user_models(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/models", request)

    @app.put("/user/transcription")
    async def set_user_transcription(request: Request):
        return await forwarder.buffered("PUT", f"{identity_url}/user/transcription", request)

    @app.get("/user/transcription")
    async def get_user_transcription(request: Request):
        return await forwarder.buffered("GET", f"{identity_url}/user/transcription", request)
