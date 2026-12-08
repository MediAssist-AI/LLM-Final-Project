import unittest

from shared.cancellation import CancellationToken


class CancellationTokenTests(unittest.TestCase):
    def test_cancel_closes_registered_response(self):
        token = CancellationToken()
        closed = []
        token.register_closer(lambda: closed.append(True))

        token.cancel()

        self.assertTrue(token.is_cancelled)
        self.assertEqual(closed, [True])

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
