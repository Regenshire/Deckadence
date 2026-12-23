"""Single-producer scanner intake. Track every frame while previous captures commit."""
from collections import deque
from contextlib import ExitStack
from threading import Condition, Lock, Thread
from uuid import uuid4

from .staging import _commit, _observe
from .tracking import CaptureTracker, Event


class UnsavedCaptures(OSError):
    """A stopped writer still has uncommitted events. Retain their IDs and crops."""

    def __init__(self, batch, pending):
        super().__init__(f"{len(pending)} scanner writes still need storage")
        self._batch = batch
        self._pending = deque(pending)

    @property
    def pending_ids(self):
        return tuple(event.capture_id for event in self._pending)

    def recover(self):
        """Retry the interrupted tail before starting a new session on this batch."""
        if not self._pending:
            return ()
        saved = []
        with self._batch.capture_owner(), self._batch.writer() as writer:
            while self._pending:
                saved.append(_commit(writer, self._pending[0]))
                self._pending.popleft()
        return tuple(saved)


class BufferedIntake:
    """One tracking thread and one ordered writer, both independent of OCR.

    Use as a context manager. The producer calls feed and takes receipts with
    poll. Only a 'queued' receipt confirms storage. Backpressure and save_failed
    both leave the offered frame unconsumed. The producer can retry that frame.
    The bound counts all pending writes, including the active one, and receipts.
    No full preview frame is enqueued. Closing drains accepted work.
    """

    def __init__(self, batch, detector, policy=None, *, capacity=8):
        if type(capacity) is not int or not 1 <= capacity <= 64:
            raise ValueError("Expected a buffer capacity between 1 and 64")
        self.batch = batch
        self.capacity = capacity
        self.tracker = CaptureTracker(detector, policy)
        self._generation = uuid4().hex
        self._producer = Lock()
        self._pending = deque()
        self._receipts = deque()
        self._changed = Condition()
        self._failure = None
        self._closing = False
        self._thread = None

    def __enter__(self):
        if self._thread is not None:
            raise RuntimeError("Intake has already been started")
        with ExitStack() as session:
            self.tracker.locked_id = session.enter_context(self.batch.capture_owner())
            thread = Thread(target=self._run, name="scan-writer")
            thread.start()
            self._thread = thread
            self._session = session.pop_all()
        return self

    def __exit__(self, *_):
        with self._session:
            with self._producer, self._changed:
                self._closing = True
                self._changed.notify_all()
            self._thread.join()
            if self._failure is not None:
                if self._pending:
                    raise UnsavedCaptures(self.batch, self._pending) from self._failure
                raise self._failure

    @property
    def generation(self):
        """Bind this value to callbacks when starting a source."""
        return self._generation

    def resume(self):
        """Start a new media clock while keeping the held card, saves and receipts."""
        with self._producer:
            if self._thread is None or self._closing:
                raise RuntimeError("Intake is not open")
            self.tracker.resume()
            self._generation = uuid4().hex
            return self._generation

    def _run(self):
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._closing or (self._pending and self._failure is None))
                if self._failure is not None or not self._pending:
                    return
            try:
                # Let SQLite wait out a short competing transaction without
                # re-encoding the crop. Only this writer waits. The producer
                # continues tracking up to the existing bounded capacity.
                with self.batch.writer(timeout=1.5) as writer:
                    while True:
                        with self._changed:
                            self._changed.wait_for(lambda: self._closing or self._pending)
                            if not self._pending:
                                return
                            current = self._pending[0]
                        # Never hold the queue lock during JPEG encoding or SQLite waits.
                        receipt = _commit(writer, current)
                        with self._changed:
                            self._pending.popleft()
                            self._receipts.append(receipt)
                            del current
                            self._changed.notify_all()
            except Exception as exc:
                # Keep the failing head and every later write in order. A retry
                # reopens the connection here, on the same dedicated thread.
                with self._changed:
                    self._failure = exc.with_traceback(None)
                    self._changed.notify_all()

    def poll(self, *, wait=False):
        """Return one ordered receipt. A failed save persists until retry_save()."""
        with self._changed:
            if wait:
                self._changed.wait_for(lambda: self._receipts or self._failure or not self._pending)
            if self._receipts:
                return self._receipts.popleft()
            if self._failure:
                return Event("save_failed", self._pending[0].capture_id if self._pending else None)
            return None

    def retry_save(self):
        """Restart the paused writer. Poll for the actual commit result."""
        with self._changed:
            if self._failure is None or self._closing:
                return False
            self._failure = None
            self._changed.notify_all()
            return True

    def feed(self, frame, timestamp_ms, *, generation=None):
        """Tag asynchronous deliveries to discard callbacks from older sources."""
        # Only serialize source changes against detection. The writer never
        # takes this lock and the producer never waits for a commit here.
        with self._producer:
            if generation is not None and (generation != self._generation or self._closing):
                return Event("stale", self.tracker.locked_id)
            return self._feed(frame, timestamp_ms)

    def _feed(self, frame, timestamp_ms):
        with self._changed:
            if self._thread is None or self._closing:
                raise RuntimeError("Intake is not open")
            if self._failure:
                return Event("save_failed", self._pending[0].capture_id if self._pending else None)
            if len(self._pending) + len(self._receipts) >= self.capacity:
                return Event("backpressure")
        # Only the producer can increase the combined size. The writer may
        # fail during detection but this frame already has a reserved slot.
        event = _observe(self.tracker, frame, timestamp_ms)
        if event.state not in ("captured", "release"):
            return event
        with self._changed:
            self._pending.append(event)
            self._changed.notify_all()
        return Event("saving" if event.state == "captured" else "releasing", event.capture_id)
