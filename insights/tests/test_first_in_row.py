"""What is clicked, and the live index readings, go before the background scans at Dhan's rate gate (data_layer/transport.Bucket)."""
import threading
import time
import unittest

from insights.data_layer import transport as T


class FirstInRow(unittest.TestCase):
    def test_a_click_does_not_wait_behind_a_scan(self):
        b, order, stop = T.Bucket(50.), [], threading.Event()

        def scan():
            while not stop.is_set():
                b.acquire()
                order.append('scan')
        jobs = [threading.Thread(target=scan, daemon=True) for _ in range(12)]
        for j in jobs:
            j.start()
        time.sleep(.2)
        waits = []

        def click():
            T.first()
            for _ in range(5):
                t = time.monotonic()
                b.acquire()
                waits.append(time.monotonic()-t)
                order.append('click')
        c = threading.Thread(target=click)
        before = len(order)
        c.start()
        c.join(5)
        stop.set()
        for j in jobs:
            j.join(5)
        self.assertEqual(len(waits), 5)
        between = order[before:before+order[before:].index('click')+1]
        self.assertLessEqual(len(between), 4)                          # at most the ones that were being served just then
        self.assertLess(max(waits), .5)
        self.assertEqual(b.front, 0)

    def test_the_mark_belongs_to_one_thread_and_to_one_request(self):
        seen = []
        T.first()
        t = threading.Thread(target=lambda: seen.append(T.is_first()))
        t.start()
        t.join()
        self.assertEqual((T.is_first(), seen), (True, [False]))
        self.assertTrue(T.first(False))
        from insights.api import create_app
        app = create_app()

        @app.get('/who-is-first')
        def who():
            return str(T.is_first())
        self.assertEqual(app.test_client().get('/who-is-first').get_data(as_text=True), 'True')
        self.assertFalse(T.is_first())


if __name__ == '__main__':
    unittest.main()
