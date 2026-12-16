class DataError(ValueError):
    """An actionable message safe to display to users."""


class SessionExpired(DataError):
    """The service no longer accepts this login."""


def clean_settings(value):
    """Never include credentials in snapshots, project parameters or backups."""
    if isinstance(value, dict):
        return {
            str(k): clean_settings(v)
            for k, v in value.items()
            if str(k).casefold() != "token"
            and not any(
                s in str(k).casefold().replace("_", "").replace("-", "")
                for s in (
                    "apikey",
                    "password",
                    "secret",
                    "credential",
                    "authorization",
                    "accesstoken",
                    "refreshtoken",
                    "sessiontoken",
                    "recoverycode",
                )
            )
        }
    if isinstance(value, (list, tuple)):
        return [clean_settings(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(getattr(value, "value", value))
