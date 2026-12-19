"""Environment isolation helper for jflow tests."""
import os

STRIP_EXACT = frozenset({
    "JFLOW_CONFIG",
    "JFLOW_GH_LOCAL",
    "JFLOW_TRUSTED_DECISIONS",
    "GH_REPO",
})


def clean_env(extra=None, *, drop=()):
    """Return os.environ stripped of inherited Git, jflow, and GH_REPO settings."""
    drop_set = STRIP_EXACT | set(drop)
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith("GIT_") and k not in drop_set
    }
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    if extra:
        env.update(extra)
    return env
