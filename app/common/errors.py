class AppError(Exception):
    """Base application error."""


class ProfileNotFoundError(AppError):
    """Raised when a profile cannot be found."""


class DuplicateProfileNameError(AppError):
    """Raised when a profile name already exists."""


class ChromeNotFoundError(AppError):
    """Raised when a Chrome executable cannot be found."""


class RuntimeStartError(AppError):
    """Raised when a profile runtime cannot be started."""


class ValidationError(AppError):
    """Raised when user or config data is invalid."""
