"""A selected run in progress stays current on every page (the app bar names it and offers its stop there); with no
run in progress, pages outside analysis do not poll."""
import tempfile
from types import SimpleNamespace
import unittest

from PySide6.QtWidgets import QApplication

from deploy.desktop_preview.photo_tasks import PhotoTasks
import photo_tasks_test as previous


class PhotoPollScopeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        api = SimpleNamespace(origin='http://127.0.0.1:9', identity='fixture-poll', transport_available=False)
        self.client = PhotoTasks(api, self.temporary.name, allow_search=True)
        self.addCleanup(self.client.close)

    def test_a_run_in_progress_keeps_polling_until_it_ends(self):
        client = self.client
        client.state['run'] = {'run_id': 'r1', 'state': 'running'}
        client.watch(True); self.assertTrue(client.poll.isActive())
        client.watch(False); self.assertTrue(client.poll.isActive(), 'leaving the analysis pages keeps the run current')
        client.poll.timeout.emit(); self.assertTrue(client.poll.isActive())
        client.state['run']['state'] = 'succeeded'
        client.poll.timeout.emit(); self.assertFalse(client.poll.isActive(), 'the first tick after the run ended stops polling')
        client.watch(True); self.assertTrue(client.poll.isActive())
        client.poll.timeout.emit(); self.assertTrue(client.poll.isActive(), 'an analysis page keeps polling a finished run')

    def test_no_run_in_progress_stops_polling_off_the_analysis_pages(self):
        client = self.client
        for run in (None, {'run_id': 'r2', 'state': 'failed'}, {'run_id': 'r3', 'state': 'cancelled'}):
            client.state['run'] = run
            client.watch(True); client.watch(False)
            self.assertFalse(client.poll.isActive(), run)


class StartAnswerAfterLeavingTest(unittest.TestCase):
    """Start, then open another page before the start answer arrives: the poll had stopped (no run yet), so the run
    that the answer reports in progress must start it again, or its state and stop stay stale until the user returns."""

    def test_a_run_reported_after_leaving_the_analysis_pages_is_followed_until_it_ends(self):
        previous.PhotoTasksTest.setUpClass()
        helper = previous.PhotoTasksTest('test_zero_is_success_and_execution_requires_explicit_confirm_start')
        helper.setUp(); self.addCleanup(helper.tearDown)
        server = {'state': 'running'}
        original = helper.fixture.route

        def present(run):
            if server['state'] != 'running':
                return run
            return {**{key: value for key, value in run.items() if key not in ('result', 'finished_at')}, 'state': 'running'}

        def route(method, path, body):
            status, data = original(method, path, body)
            if isinstance(data, dict) and isinstance(data.get('run'), dict):
                data = {**data, 'run': present(data['run'])}
            if isinstance(data, dict) and isinstance(data.get('runs'), list):
                data = {**data, 'runs': [present(run) for run in data['runs']]}
            return status, data
        helper.fixture.route = route
        client = helper.client
        helper.prepare()
        client.watch(True)
        client.startRun()                       # the start request is on its way
        client.watch(False)                     # another page opens before its answer
        self.assertFalse(client.poll.isActive(), 'no run was known when the page was left')
        helper.wait(lambda: client.state['run'] is not None)
        self.assertEqual(client.state['run']['state'], 'running')
        self.assertTrue(client.poll.isActive(), 'the run the start answer reports in progress is followed')
        server['state'] = 'succeeded'
        client.poll.timeout.emit()
        helper.wait(lambda: client.state['run']['state'] == 'succeeded')
        client.poll.timeout.emit()
        self.assertFalse(client.poll.isActive(), 'the first tick after the run ended stops polling')


if __name__ == '__main__':
    unittest.main()
