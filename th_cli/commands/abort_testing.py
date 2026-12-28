#
# Copyright (c) 2025 Project CHIP Authors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

import time

import click
from httpx import Timeout, TimeoutException

from th_cli.api_lib_autogen.api.test_run_executions_api import SyncTestRunExecutionsApi
from th_cli.api_lib_autogen.api_client import SyncApis
from th_cli.api_lib_autogen.exceptions import ResponseHandlingException, UnexpectedResponse
from th_cli.client import get_client
from th_cli.colorize import colorize_cmd_help, colorize_help, colorize_success
from th_cli.exceptions import CLIError, handle_api_error

# The abort request is asynchronous: the backend acknowledges it and tears the run down afterwards.
CONFIRMATION_TIMEOUT_SECONDS = 60.0
CONFIRMATION_POLL_INTERVAL_SECONDS = 1.0


def _wait_until_idle(test_run_executions_api: SyncTestRunExecutionsApi, timeout: float, interval: float) -> bool:
    """Poll the test runner status until it is IDLE. Returns False if the timeout expires first."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            status = test_run_executions_api.get_test_runner_status_api_v1_test_run_executions_status_get()
            state = status.state
            if (state.value if hasattr(state, "value") else str(state)).lower() == "idle":
                return True
        except ResponseHandlingException:
            pass  # Transient connection error while the backend tears the run down; keep polling
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


def _confirm_abort(test_run_executions_api: SyncTestRunExecutionsApi) -> None:
    click.echo("Waiting for the test runner to become IDLE...")
    if not _wait_until_idle(test_run_executions_api, CONFIRMATION_TIMEOUT_SECONDS, CONFIRMATION_POLL_INTERVAL_SECONDS):
        raise CLIError(
            f"Abort not confirmed: test runner is not IDLE after {CONFIRMATION_TIMEOUT_SECONDS:.0f}s. "
            "Check it with `th-cli test-runner-status`."
        )
    click.echo(colorize_success("Abort confirmed: test runner is IDLE and ready for the next test run"))


@click.command(
    short_help=colorize_help("Cancel the current testing"),
    help=colorize_cmd_help("abort_testing", "Abort the current test run execution"),
)
@click.option(
    "--confirmation",
    is_flag=True,
    default=False,
    help=colorize_help(
        "Wait until the abort is confirmed (test runner status is IDLE, ready for the next test run) "
        "before returning. Exits with an error if this does not happen within 60 seconds."
    ),
)
def abort_testing(confirmation: bool) -> None:
    """Abort the current test run execution"""
    client = None
    try:
        # Create client with extended timeout for abort operation
        timeout = Timeout(30.0, connect=10.0)  # 30s total, 10s connect
        client = get_client()
        client._async_client.timeout = timeout

        sync_apis = SyncApis(client)
        test_run_executions_api = sync_apis.test_run_executions_api

        response = test_run_executions_api.abort_testing_api_v1_test_run_executions_abort_testing_post()
        click.echo(colorize_success(response.get("detail", "Testing aborted")))

        if confirmation:
            _confirm_abort(test_run_executions_api)
    except ResponseHandlingException as e:
        # Handle timeout and connection errors
        if isinstance(e.error, TimeoutException):
            click.echo(colorize_success("Abort request sent (backend may still be processing)"))
            if confirmation:
                _confirm_abort(test_run_executions_api)
        else:
            click.echo(f"Error aborting test: {e}", err=True)
    except CLIError:
        raise  # Re-raise CLI Errors as-is
    except UnexpectedResponse as e:
        handle_api_error(e, "abort testing")
    finally:
        if client:
            client.close()
