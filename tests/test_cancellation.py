import unittest
from threading import Event, Thread

from shared.cancellation import CancellationToken


class CancellationTokenTests(unittest.TestCase):
    def test_cancel_closes_registered_response(self):
        token = CancellationToken()
        closed = []
        token.register_closer(lambda: closed.append(True))

        token.cancel()

        self.assertTrue(token.is_cancelled)
        self.assertEqual(closed, [True])

    def test_background_cancel_returns_while_response_close_is_blocked(self):
        token = CancellationToken()
        closing, release, returned = Event(), Event(), Event()

        def close_response():
            closing.set()
            release.wait(5)

        def request_cancel():
            token.cancel(background=True)
            returned.set()

        token.register_closer(close_response)
        worker = Thread(target=request_cancel, daemon=True)
        worker.start()
        try:
            self.assertTrue(closing.wait(2))
            self.assertTrue(token.is_cancelled)
            self.assertTrue(returned.wait(1))
        finally:
            release.set()
            worker.join(2)

    def test_register_after_cancel_closes_immediately(self):
        token = CancellationToken()
        token.cancel()
        closed = []

        token.register_closer(lambda: closed.append(True))

        self.assertEqual(closed, [True])

    def test_unregistered_response_is_not_closed(self):
        token = CancellationToken()
        closed = []
        closer = lambda: closed.append(True)
        token.register_closer(closer)
        token.unregister_closer(closer)
        token.cancel()

        self.assertEqual(closed, [])


if __name__ == "__main__":
    unittest.main()
