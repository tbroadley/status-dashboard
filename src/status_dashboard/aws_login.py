"""Automatic `aws sso login` when task storage reports expired AWS credentials."""

import asyncio
import contextlib
import ctypes
import logging
import os
import shutil
import sys

logger = logging.getLogger(__name__)

# `aws sso login` waits for the user to approve the sign-in in the browser.
LOGIN_TIMEOUT_SECONDS = 300
# Credentials that look expired are reloaded and tried once more after this
# long, before any sign-in: usually another process was renewing them.
RECHECK_AFTER_SECONDS = 2
# After a sign-in that failed or was ignored, wait this long before opening
# the browser again, so a dashboard left alone doesn't keep opening tabs.
RETRY_AFTER_SECONDS = 15 * 60


def enabled() -> bool:
    """Whether to run `aws sso login` automatically (`AWS_AUTO_SSO_LOGIN`, default on)."""
    raw = os.environ.get("AWS_AUTO_SSO_LOGIN", "true")
    return raw.strip().lower() not in ("0", "false", "no", "off")


def user_present() -> bool:
    """Whether someone is likely at the machine to approve a sign-in.

    On macOS the display is asleep while the machine is idle or briefly awake
    with the lid closed. A login started then opens a browser tab nobody sees
    and fails, so callers wait for the display to come back.
    """
    if sys.platform != "darwin":
        return True
    try:
        graphics = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        )
        graphics.CGMainDisplayID.restype = ctypes.c_uint32
        graphics.CGDisplayIsAsleep.argtypes = [ctypes.c_uint32]
        graphics.CGDisplayIsAsleep.restype = ctypes.c_uint32
        return not graphics.CGDisplayIsAsleep(graphics.CGMainDisplayID())
    except (OSError, AttributeError):
        return True


async def sso_login() -> bool:
    """Run `aws sso login` for the current profile; return whether it succeeded.

    It opens the sign-in page in the browser and returns once the user
    approves it. Output is discarded; failures are logged, never raised.
    Cancelling the call (e.g. quitting the app) stops the login.
    """
    aws = shutil.which("aws")
    if aws is None:
        logger.warning("AWS sign-in required, but the aws CLI is not installed")
        return False
    try:
        process = await asyncio.create_subprocess_exec(
            aws,
            "sso",
            "login",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as error:
        logger.warning("Could not run aws sso login: %s", type(error).__name__)
        return False
    try:
        returncode = await asyncio.wait_for(process.wait(), LOGIN_TIMEOUT_SECONDS)
    except TimeoutError:
        logger.warning("aws sso login was not approved in time")
        return False
    finally:
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
    if returncode != 0:
        logger.warning("aws sso login failed with exit code %d", returncode)
        return False
    return True
