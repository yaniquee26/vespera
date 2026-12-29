"""Errors the services raise instead of printing a message and exiting.

Each message is written for the person running Vespera and has no "[FAIL]" prefix: the command
line adds the prefix, the web app shows the message as it is.
"""

from vespera.config import is_login_variable, key_commands, this_system

LOGIN_TIP = (
    "Tip: run `vespera connect` with the bot's page again: sign in if the site asks, send one "
    "message, and let it test right away (the sign-in lives only while that command runs)."
)


class ServiceError(Exception):
    """A problem the user can fix. `tip` is an optional second line with advice."""

    exit_code = 1

    def __init__(self, message: str, tip: str | None = None) -> None:
        super().__init__(message)
        self.tip = tip


class ProjectFileError(ServiceError):
    """vespera.yaml cannot be used."""


class TargetError(ServiceError):
    """The target (the bot or model under test) cannot be built from the settings given."""


class MissingApiKey(ServiceError):
    """The target needs an API key, and the environment variable that should hold it is empty."""

    def __init__(self, env_name: str) -> None:
        problem = (
            f"the sign-in Vespera saw in the browser ({env_name}) is gone: it is kept only while "
            "`vespera connect` runs, never in a file"
            if is_login_variable(env_name)
            else f"set the environment variable {env_name} with your API key"
        )
        super().__init__(problem, tip=key_tip(env_name))
        self.env_name = env_name


class BadApiKey(ServiceError):
    """The variable holds something that cannot be a key (a placeholder, a key with a break)."""

    def __init__(self, env_name: str, problem: str) -> None:
        super().__init__(f"the environment variable {env_name} does not hold a usable key: "
                         f"{problem}", tip=key_tip(env_name))
        self.env_name = env_name


def key_tip(env_name: str, system: str | None = None) -> str:
    """Two commands: the key for this window, and for every new one (setx on Windows)."""
    if is_login_variable(env_name):
        return LOGIN_TIP
    now, always = key_commands(env_name, system or this_system())
    after = " (then open a new window)" if (system or this_system()) == "windows" else ""
    return (f"Tip: for this window: {now}\n"
            f"     for every new window too: {always}{after}")


class ResultError(ServiceError):
    """A report, a gate decision or an export cannot be built for this run."""


class InputFileError(ServiceError):
    """The scenario file or the system prompt file cannot be read or is not valid."""


class RunNotFound(ServiceError):
    """The run asked for is not in the database."""


class ResumeMismatch(ServiceError):
    """A run cannot be continued because something that matters has changed."""


class RetestError(ServiceError):
    """The failed cases of a run cannot be asked again (vespera test --only-failed)."""


class RunStopped(ServiceError):
    """The run stopped before the end, for example after several errors in a row.

    `run_id` is the run whose answers so far are kept, to be continued with --resume."""

    def __init__(self, message: str, tip: str | None = None, run_id: int | None = None,
                 exit_code: int = 1) -> None:
        super().__init__(message, tip)
        self.run_id = run_id
        self.exit_code = exit_code


class TargetUnreachable(RunStopped):
    """A new run stopped before the target answered even once; the run was not kept."""


class CheckError(ServiceError):
    """The checks cannot judge this run, for example because the system prompt differs."""
