"""Power Off admission, streaming drain, startup identity, and cleanup."""
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from flask import Flask, Response, render_template_string

from runtime_lifecycle import InstallationLock, Launch, APPLICATION_ID
from ui.lifecycle import register_lifecycle_routes, ServerOwner
from ui.updates import register_update_routes


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.busy = False
        self.app = Flask(__name__)
        self.app.testing = True
        self.manager = register_update_routes(self.app, root=self.root, version="3.4.3", port=5050,
                                             activity_check=lambda: self.busy, packaged=False)
        self.lifecycle = register_lifecycle_routes(self.app, self.manager)
        self.stopped = Mock()
        self.lifecycle.stop_server = self.stopped
        self.client = self.app.test_client()
        self.headers = {"X-Deckadence-Power-Token": self.lifecycle.token}

        @self.app.get("/")
        def index():
            return render_template_string("{{ global_power_token }}")

        @self.app.get("/stream")
        def stream():
            def contents():
                yield b"first"
                yield b"last"
            return Response(contents())

    def power_off(self, **kwargs):
        return self.client.post("/maintenance/lifecycle/power-off", headers=self.headers, **kwargs)

    def join_shutdown(self):
        if self.lifecycle.worker:
            self.lifecycle.worker.join(3)
            self.assertFalse(self.lifecycle.worker.is_alive())

    def test_local_control_only_and_uncacheable_pages(self):
        with self.client.get("/") as local:
            self.assertEqual(local.text, self.lifecycle.token)
            self.assertEqual(local.headers["Cache-Control"], "no-store")
        with self.client.get("/", environ_overrides={"REMOTE_ADDR": "192.168.1.2"}) as remote:
            self.assertEqual(remote.text, "")
        with self.client.get("/maintenance/lifecycle/health") as health:
            self.assertEqual(health.json["application"], "deckadence")
            self.assertNotIn(self.lifecycle.token, health.text)
            self.assertEqual(health.headers["Cache-Control"], "no-store")

    def test_foreign_stale_and_lan_requests_do_not_change_state(self):
        path = "/maintenance/lifecycle/power-off"
        for headers, environment in [
            ({}, {}), ({"X-Deckadence-Power-Token": "stale"}, {}),
            ({**self.headers, "Origin": "https://foreign.test"}, {}),
            ({**self.headers, "Sec-Fetch-Site": "cross-site"}, {}),
            ({**self.headers, "X-Forwarded-For": "127.0.0.1"}, {"REMOTE_ADDR": "192.168.1.20"}),
            (self.headers, {"HTTP_HOST": "192.168.1.1:5050"}),
        ]:
            with self.subTest(headers=headers, environment=environment):
                response = self.client.post(path, headers=headers, environ_overrides=environment)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(self.manager.lifecycle_state, "running")
        with self.client.get(path) as response:
            self.assertEqual(response.status_code, 405)
        self.stopped.assert_not_called()

    def test_shutdown_is_idempotent_and_blocks_new_work_and_updates(self):
        self.assertEqual(self.power_off().status_code, 202)
        worker = self.lifecycle.worker
        self.assertEqual(self.power_off().status_code, 202)
        self.assertIs(worker, self.lifecycle.worker)
        self.assertEqual(self.client.get("/").status_code, 503)
        self.manager.unsupported = ""
        with self.assertRaisesRegex(ValueError, "powering off"):
            self.manager.start("check")
        with self.assertRaisesRegex(ValueError, "powering off"):
            self.manager.start_plugin_updates()
        self.join_shutdown()
        self.stopped.assert_called_once()
        self.assertEqual(self.manager.lifecycle_state, "stopped")
        self.assertFalse((self.root / ".deckadence-update/transaction.json").exists())

    def test_busy_jobs_and_updates_refuse_shutdown(self):
        self.busy = True
        self.assertEqual(self.power_off().status_code, 409)
        self.busy = False
        for state in ("checking", "downloading", "verifying", "installing"):
            self.manager.state["state"] = state
            self.assertEqual(self.power_off().status_code, 409)
        self.manager.state["state"] = "idle"
        self.manager.plugin_updates["state"] = "updating"
        self.assertEqual(self.power_off().status_code, 409)
        self.assertEqual(self.manager.lifecycle_state, "running")
        self.stopped.assert_not_called()

    def test_external_host_reports_unsupported(self):
        self.lifecycle.stop_server = None
        self.assertEqual(self.power_off().status_code, 503)
        self.assertEqual(self.manager.lifecycle_state, "running")

    def test_shutdown_waits_until_stream_response_is_closed(self):
        stream = self.client.get("/stream", buffered=False)
        self.addCleanup(stream.close)
        self.assertEqual(self.manager.active_requests, 1)
        self.assertEqual(self.power_off().status_code, 202)
        time.sleep(0.4)
        self.stopped.assert_not_called()
        stream.close()
        self.join_shutdown()
        self.assertEqual(self.manager.active_requests, 0)
        self.stopped.assert_called_once()
        stream.close()
        self.assertEqual(self.manager.active_requests, 0)

    def test_drain_timeout_reopens_admission_before_any_cleanup(self):
        self.lifecycle.drain_timeout = 0.01
        stream = self.client.get("/stream", buffered=False)
        self.addCleanup(stream.close)
        self.power_off()
        with self.assertLogs(self.app.logger, level="ERROR"):
            self.join_shutdown()
        self.assertEqual(self.manager.lifecycle_state, "running")
        self.assertIn("cancelled", self.lifecycle.message)
        self.stopped.assert_not_called()

    def test_newly_admitted_job_cancels_shutdown_before_cleanup(self):
        stream = self.client.get("/stream", buffered=False)
        self.power_off()
        self.busy = True
        stream.close()
        with self.assertLogs(self.app.logger, level="ERROR"):
            self.join_shutdown()
        self.assertEqual(self.manager.lifecycle_state, "running")
        self.stopped.assert_not_called()

    def test_update_gate_also_counts_streams_to_close(self):
        stream = self.client.get("/stream", buffered=False)
        self.manager.installing = True
        self.assertEqual(self.manager.active_requests, 1)
        self.assertEqual(self.client.get("/").status_code, 503)
        self.assertEqual(self.client.get("/maintenance/updates/status").status_code, 200)
        stream.close()
        self.assertEqual(self.manager.active_requests, 0)

    def test_cleanup_failure_does_not_reopen_a_partly_closed_app(self):
        self.stopped.side_effect = RuntimeError("cleanup failed")
        self.power_off()
        with self.assertLogs(self.app.logger, level="ERROR"):
            self.join_shutdown()
        self.assertEqual(self.manager.lifecycle_state, "stopping")
        self.assertEqual(self.client.get("/").status_code, 503)

    def test_server_cleanup_is_once_and_closes_http_even_when_service_fails(self):
        server = Mock()
        first, second = Mock(side_effect=RuntimeError("service failed")), Mock()
        socket_map = {}
        owner = ServerOwner(self.app, server, socket_map, [("first", first), ("second", second)])
        with patch("waitress.wasyncore.close_all") as close, self.assertLogs(self.app.logger, level="ERROR"):
            owner.close()
            owner.close()
        first.assert_called_once()
        second.assert_called_once()
        server.task_dispatcher.shutdown.assert_called_once()
        close.assert_called_once_with(map=socket_map)
        self.assertEqual(len(owner.errors), 1)


class StartupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_installation_lock_releases_for_restart(self):
        first, second = InstallationLock(self.root), InstallationLock(self.root)
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        self.assertTrue(first.acquire())
        self.assertFalse(second.acquire())
        first.close()
        self.assertTrue(second.acquire())

    def test_duplicate_launch_reuses_matching_ready_instance(self):
        launch = Launch(self.root, 5050)
        ready = dict(application=APPLICATION_ID, installation=launch.installation, state="running")
        with patch("runtime_lifecycle.probe", return_value=ready), patch("runtime_lifecycle.open_browser") as opened:
            self.assertFalse(launch.acquire())
        opened.assert_called_once_with(launch.url)
        self.assertIsNone(launch.lock.file)

    def test_unrelated_port_owner_is_not_stopped_or_reused(self):
        launch = Launch(self.root, 5050)
        with patch("runtime_lifecycle.probe", return_value=None), patch("runtime_lifecycle.port_in_use", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "already in use"):
                launch.acquire()
        self.assertIsNone(launch.lock.file)

    def test_browser_waits_for_this_process_readiness(self):
        launch = Launch(self.root, 5050)
        ready = dict(application=APPLICATION_ID, installation=launch.installation, state="running", run_id="current")
        opened = threading.Event()
        with patch("runtime_lifecycle.probe", side_effect=[None, {**ready, "run_id": "old"}, ready]) as probe, \
                patch("runtime_lifecycle.open_browser", side_effect=lambda url: opened.set()):
            launch.open_when_ready("current", timeout=2)
            self.assertTrue(opened.wait(3))
            self.assertEqual(probe.call_count, 3)


if __name__ == "__main__":
    unittest.main()
