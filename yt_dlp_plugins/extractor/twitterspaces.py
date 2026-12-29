# Twitter Spaces --live-from-start support.
# Upstream only returns the live-edge playlist; the master_playlist.m3u8
# next to it leads to a snapshot of every chunk from the start (the
# technique twspace-dl, GPL-2.0, uses), whose bare chunk names resolve
# against the master playlist's directory. Audio Spaces only; this
# override also covers Spaces embedded in tweets.
import datetime
import functools
import re
import time
import urllib.parse

from yt_dlp.extractor.twitter import TwitterSpacesIE
from yt_dlp.networking import Request
from yt_dlp.utils import ExtractorError, int_or_none, traverse_obj


class _TwitterSpacesIE(TwitterSpacesIE, plugin_name='fromstart'):
    _TESTS = []

    _POLL_INTERVAL = 3
    # The final snapshot can lag the actual end by over a minute.
    _STABLE_AFTER_END = 180
    _STATE_CHECK_INTERVAL = 15
    _UNKNOWN_STATE_TIMEOUT = 300
    _HEADERS = {'Referer': 'https://twitter.com/', 'Accept-Encoding': 'identity'}

    def _real_extract(self, url):
        info = super()._real_extract(url)
        formats = info.get('formats') or []
        if (not self.get_param('live_from_start')
                or info.get('live_status') != 'is_live'
                or not formats
                or any(fmt.get('is_from_start') for fmt in formats)):
            return info
        dyn_url = formats[0].get('url') or ''
        if '/audio-space/' not in dyn_url:
            self.report_warning(
                '--live-from-start is only supported for audio Spaces; '
                'use --no-live-from-start to download from now',
                video_id=info.get('id'))
            return info
        master_url = ''.join(dyn_url.partition('/audio-space/')[:2]) + 'master_playlist.m3u8'
        fmt = dict(formats[0])
        fmt.update({
            'protocol': 'http_dash_segments_generator',
            'fragment_base_url': master_url.rsplit('/', 1)[0] + '/',
            'fragments': functools.partial(
                self._live_fragments, info['id'], master_url, dyn_url),
            'is_from_start': True,
        })
        info['formats'] = [fmt]
        return info

    def _fetch_playlist(self, url, space_id):
        return self._download_webpage(
            url, space_id, note=False, errnote=False,
            fatal=False, headers=self._HEADERS)

    def _snapshot_chunks(self, space_id, master_url):
        # Master must be re-fetched every time (a reused rendition URL
        # serves a stale snapshot), and the CDN truncates these
        # playlists often enough that plain retries are worthwhile.
        for attempt in range(30):
            snapshot = self._snapshot_chunks_once(space_id, master_url)
            if snapshot is not None:
                return snapshot
            time.sleep(1)
        return None

    def _snapshot_chunks_once(self, space_id, master_url):
        master = self._fetch_playlist(master_url, space_id)
        if not master:
            return None
        rendition = next(
            (line.strip() for line in master.splitlines()
             if line.strip() and not line.startswith('#')), None)
        if not rendition:
            return None
        playlist = self._fetch_playlist(
            urllib.parse.urljoin(master_url, rendition), space_id)
        return self._parse_chunks(playlist) if playlist else None

    def _dynamic_chunks(self, space_id, dyn_url):
        for attempt in range(3):
            playlist = self._fetch_playlist(dyn_url, space_id)
            if playlist:
                return self._parse_chunks(playlist)
            time.sleep(1)
        return None

    @staticmethod
    def _parse_chunks(playlist):
        # ([(index, name, duration)], end_time); end_time is when the
        # last chunk ends, from PROGRAM-DATE-TIME plus duration.
        chunks, duration, start_time, end_time = [], None, None, None
        for line in playlist.splitlines():
            line = line.strip()
            if line.startswith('#EXT-X-PROGRAM-DATE-TIME:'):
                start_time = datetime.datetime.fromisoformat(
                    line[25:].replace('Z', '+00:00')).timestamp()
            elif line.startswith('#EXTINF:'):
                duration = float(line[8:].split(',')[0])
            elif line and not line.startswith('#'):
                name = line.split('?')[0]
                mobj = re.match(r'chunk_\d+_(\d+)_', name)
                chunks.append((
                    int(mobj.group(1)) if mobj else len(chunks),
                    name, duration))
                if start_time is not None and duration is not None:
                    end_time = start_time + duration
                duration = start_time = None
        return chunks, end_time

    def _clear_guest_token(self):
        self._guest_token_cache = None
        self.__dict__.pop('_fetch_guest_token', None)

    def _space_state(self, space_id):
        if not self.is_logged_in and not getattr(self, '_guest_token_cache', None):
            # Upstream refetches a guest token on every API call;
            # cache it so polling does not spam guest/activate.
            try:
                token = self._fetch_guest_token(space_id)
            except Exception:
                token = None
            if token:
                self._guest_token_cache = token
                self._fetch_guest_token = lambda display_id: token
        try:
            data = self._call_graphql_api(
                'zm3JmUpYWDXIUsf_33-ZrA/AudioSpaceById', space_id)
        except Exception:
            # Keep the cached token: clearing it here makes every
            # state check refetch one (e.g. while the API 403s after
            # the Space ends).
            return None, None
        metadata = traverse_obj(data, ('audioSpace', 'metadata', {dict})) or {}
        if not metadata:
            # An expired token can come back empty instead of erroring.
            self._clear_guest_token()
        return (traverse_obj(metadata, ('state', {str.lower})),
                int_or_none(metadata.get('ended_at'), scale=1000))

    def _tail_reached(self, snapshot_max, dyn_last_seen):
        return snapshot_max >= dyn_last_seen >= 0

    def _chunk_available(self, space_id, master_url, name):
        url = urllib.parse.urljoin(master_url, name)
        response = self._request_webpage(
            Request(url, method='HEAD'), space_id, note=False,
            errnote=False, fatal=False, headers=self._HEADERS,
            expected_status=404)
        if response is None:
            return False
        response.close()
        return response.status == 200

    def _live_fragments(self, space_id, master_url, dyn_url, ctx):
        last_seen, failures = -1, 0
        pending, snapshot_end, snapshot_max = None, None, -1
        dyn_last_seen, dyn_last_ok = -1, None
        ended_known = False
        started, probed = False, -1
        last_growth = last_success = time.time()
        state, ended_at, checked_at = None, None, 0
        while True:
            snapshot = None
            if last_seen >= 0 and not ended_known:
                snapshot = self._dynamic_chunks(space_id, dyn_url)
                if snapshot and snapshot[0]:
                    dyn_last_seen = max(dyn_last_seen, snapshot[0][-1][0])
                    dyn_last_ok = time.time()
            if (not snapshot or not snapshot[0]
                    or snapshot[0][0][0] > last_seen + 1):
                # Dynamic failed, was empty, or a gap opened past its
                # window: fall back to a snapshot. If that fails too,
                # last_seen stays put so no chunk is silently skipped.
                snapshot = self._snapshot_chunks(space_id, master_url)
                if snapshot is not None:
                    snapshot_end = snapshot[1]
                    if snapshot[0]:
                        snapshot_max = max(snapshot_max, snapshot[0][-1][0])
            if snapshot is None:
                failures += 1
                if last_seen < 0 and failures >= 2:
                    raise ExtractorError(
                        'Unable to fetch the Space snapshot playlist',
                        video_id=space_id)
            else:
                failures = 0
                last_success = time.time()
                if not started and snapshot[0]:
                    # Muted intervals have no chunk file at all, and a
                    # missing first fragment makes the downloader give
                    # up on the whole file: skip to the first chunk
                    # that actually exists.
                    for index, name, duration in snapshot[0]:
                        if index <= probed:
                            continue
                        if self._chunk_available(space_id, master_url, name):
                            started = True
                            if index > snapshot[0][0][0]:
                                self.report_warning(
                                    f'First {index - snapshot[0][0][0]} chunks '
                                    'are unavailable (muted?); skipping',
                                    video_id=space_id)
                            last_seen = index - 1
                            break
                        probed = index
                    if not started:
                        last_growth = time.time()
                new = [chunk for chunk in snapshot[0]
                       if started and chunk[0] > last_seen]
                if new:
                    last_seen = new[-1][0]
                    last_growth = time.time()
                    # Hold back the newest chunk: it can be listed
                    # before the file itself is served (404).
                    queue = ([pending] if pending else []) + new
                    pending = queue.pop()
                    for index, name, duration in queue:
                        yield {'path': name, 'duration': duration}
            now = time.time()
            if now - last_success >= 600:
                # Outside the state branch on purpose: this must also
                # fire when the API keeps answering "ended" while
                # playlist fetches keep failing, or it loops forever.
                self.report_warning(
                    'No successful playlist fetch for 10 minutes; '
                    'the end of the recording may be missing',
                    video_id=space_id)
                break
            if now - last_growth >= 30:
                if now - checked_at >= self._STATE_CHECK_INTERVAL:
                    state, ended_at = self._space_state(space_id)
                    checked_at = now
                # Stability only counts while fetches succeed: a
                # failing fetch is not evidence growth stopped.
                fresh = now - last_success <= 60
                if state and state != 'running':
                    ended_known = True
                    if ((self._tail_reached(snapshot_max, dyn_last_seen)
                            and dyn_last_seen == last_seen
                            and fresh)
                            or (ended_at and snapshot_end
                                and snapshot_end >= ended_at - 1)
                            or (now - last_growth >= self._STABLE_AFTER_END
                                and fresh)):
                        break
                elif not state and fresh and (
                        (dyn_last_ok and now - dyn_last_ok >= 60
                         and self._tail_reached(snapshot_max, dyn_last_seen))
                        or now - last_growth >= self._UNKNOWN_STATE_TIMEOUT):
                    self.report_warning(
                        'Space snapshot stopped growing; finishing',
                        video_id=space_id)
                    break
            time.sleep(self._POLL_INTERVAL)
        if pending:
            yield {'path': pending[1], 'duration': pending[2]}
