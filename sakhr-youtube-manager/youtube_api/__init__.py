"""YouTube API package: OAuth 2.0, QuotaTracker, Sandbox/Google clients, and staging."""

from youtube_api.client import (
    GoogleYouTubeClient,
    LiveModeDisabledError,
    SandboxYouTubeClient,
    UploadResult,
    YouTubeClientProtocol,
    YouTubeOperationForbiddenError,
)
from youtube_api.oauth import (
    DEFAULT_LEAST_PRIVILEGE_SCOPES,
    OAuthSecurityError,
    OAuthTokenResponse,
    YouTubeOAuthManager,
)
from youtube_api.quotas import (
    DEFAULT_DAILY_LIMITS,
    OPERATION_UNIT_COSTS,
    QuotaExceededError,
    QuotaTracker,
)
from youtube_api.sandbox_adapter import (
    LivePublishingDisabledError,
    YouTubeDraftPackage,
    YouTubeSandboxAdapter,
)

__all__ = [
    "DEFAULT_DAILY_LIMITS",
    "DEFAULT_LEAST_PRIVILEGE_SCOPES",
    "GoogleYouTubeClient",
    "LiveModeDisabledError",
    "LivePublishingDisabledError",
    "OAuthSecurityError",
    "OAuthTokenResponse",
    "OPERATION_UNIT_COSTS",
    "QuotaExceededError",
    "QuotaTracker",
    "SandboxYouTubeClient",
    "UploadResult",
    "YouTubeClientProtocol",
    "YouTubeDraftPackage",
    "YouTubeOAuthManager",
    "YouTubeOperationForbiddenError",
    "YouTubeSandboxAdapter",
]
