"""Optional per-session audio transport. No WebSocket, browser or pygame calls.

Integrator forwards queued events and returns actual client playback ACKs.
All methods are thread-safe; one channel per workout, multiple player handles.
"""
import base64
from pathlib import Path
from queue import SimpleQueue, Empty
import threading
import time
import uuid


class RemoteAudioChannel:
    def __init__(self, session_id):
        self.session_id = str(session_id)
        self.events = SimpleQueue()
        self.lock = threading.RLock()
        self.active = None
        self.closed = False
        self.last_end = float('-inf')

    def emit(self, event):
        self.events.put({**event, 'session_id': self.session_id})

    def poll_events(self):
        """Drain in order; call from a single transport consumer."""
        with self.lock:
            self._expire()
            events = []
            while True:
                try: events.append(self.events.get_nowait())
                except Empty: return events

    def player(self):
        return _RemotePlayer(self)

    def close(self):
        """Cancel active playback and refuse further offers (e.g. disconnect)."""
        with self.lock:
            self.closed = True
            self._end(False, cancel=True)

    def _expire(self):
        a = self.active
        if a and time.monotonic() >= a['deadline']:
            self._end(False, cancel=True)

    def _end(self, completed, *, cancel=False):
        a = self.active
        if a is None: return
        self.active = None
        self.last_end = time.monotonic()
        a['player'].completed = completed
        if cancel:
            self.emit({'type':'audio_cancel', 'audio_id':a['id']})
        a['player'].done.set()

    def acknowledge(self, audio_id, state):
        """Call ONLY for the authenticated owner of this channel.
        'playing' from actual browser playing event, 'ended' or 'error'.
        """
        with self.lock:
            self._expire()
            a = self.active
            if a is None or a['id'] != audio_id: return False
            if state == 'playing':
                if not a['started']:
                    a['started'] = True
                    a['deadline'] = time.monotonic() + 60
                    if a['on_started'] is not None: a['on_started']()
                return True
            if state == 'ended' and a['started']:
                self._end(True)
                return True
            if state == 'error':
                self._end(False)
                return True
            return False


class _RemotePlayer:
    def __init__(self, channel):
        self.channel = channel
        self.completed = False
        self.closed = False
        self.done = threading.Event()
        self.done.set()

    def play(self, data, *, gap=2.0, kind='coach', on_started=None):
        c = self.channel
        with c.lock:
            c._expire()
            if self.closed or c.closed or c.active is not None or time.monotonic()-c.last_end < gap:
                return False
            try:
                mp3 = data.read_bytes() if isinstance(data, Path) else bytes(data)
            except (OSError, TypeError, ValueError): return False
            if not mp3: return False
            aid = str(uuid.uuid4())
            self.completed = False
            self.done.clear()
            c.active = dict(id=aid, player=self, started=False, on_started=on_started,
                            deadline=time.monotonic()+(20 if kind=='summary' else 5))
            c.emit(dict(type='audio_offer', audio_id=aid, kind=kind,
                        mime_type='audio/mpeg', audio_base64=base64.b64encode(mp3).decode('ascii')))
            return True

    def play_when_ready(self, data, seconds=4, *, kind='coach', on_started=None):
        deadline = time.monotonic()+seconds
        while not self.closed and not self.channel.closed:
            if self.play(data,kind=kind,on_started=on_started): return True
            if time.monotonic() >= deadline: return False
            time.sleep(.03)
        return False

    def wait(self, seconds=30):
        deadline = time.monotonic()+seconds
        while not self.done.is_set() and time.monotonic()<deadline:
            self.done.wait(min(.1,max(0,deadline-time.monotonic())))
            with self.channel.lock: self.channel._expire()

    def close(self):
        c = self.channel
        with c.lock:
            self.closed = True
            if c.active and c.active['player'] is self: c._end(False,cancel=True)
            self.done.set()
