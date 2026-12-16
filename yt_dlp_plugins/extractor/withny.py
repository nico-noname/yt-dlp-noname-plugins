# ==============================================================================
# Based on: https://github.com/c-basalt/yt-dlp/blob/withny-extractor/yt_dlp/extractor/withny.py
# Original c-basalt
# ==============================================================================

import itertools
import json
import random
import re

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.networking import Request
from yt_dlp.utils import (
    ExtractorError,
    UserNotLive,
    clean_html,
    int_or_none,
    parse_iso8601,
    traverse_obj,
    url_or_none,
)

# Workaround for an upstream yt-dlp bug: the websockets request handler passes
# the handshake response's raw `websockets.datastructures.Headers` to
# yt_dlp.networking.common.Response, whose __init__ iterates headers.items().
# Headers.__getitem__ raises MultipleValuesError when a header appears more
# than once, and withny's handshake response sends multiple Set-Cookie
# headers, so a live-channel request fails with:
#   [websockets] Unexpected error: MultipleValuesError: 'set-cookie'
# Same fix as c-basalt's fork (yt_dlp/networking/_websockets.py): convert the
# headers via raw_items() into an email.message.Message first. Harmless when
# there are no duplicate headers, and redundant if upstream ever fixes it.
try:
    import io as _io
    from email.message import Message as _Message

    from yt_dlp.networking import _websockets as _yt_dlp_websockets
    from yt_dlp.networking.websocket import WebSocketResponse as _WebSocketResponse

    class _FixedWebsocketsResponseAdapter(_yt_dlp_websockets.WebsocketsResponseAdapter):
        def __init__(self, ws, url):
            headers = _Message()
            for name, value in ws.response.headers.raw_items():
                headers.add_header(name, value)
            _WebSocketResponse.__init__(
                self,
                fp=_io.BytesIO(ws.response.body or b''),
                url=url,
                headers=headers,
                status=ws.response.status_code,
                reason=ws.response.reason_phrase,
            )
            self._ws = ws
            # yt-dlp master added _stack (from_context); keep the attribute
            # present so the inherited close() works there too.
            self._stack = None

    _yt_dlp_websockets.WebsocketsResponseAdapter = _FixedWebsocketsResponseAdapter
except Exception:
    # websockets not installed, or yt-dlp internals changed: the plugin still
    # loads, live extraction just fails the same way it did before.
    pass


class WithnyBaseIE(InfoExtractor):
    _VALID_URL = False
    def _download_webpage(self, url, video_id, login_msg='You need to login to access video', **kwargs):
        webpage, urlh = self._download_webpage_handle(url, video_id, **kwargs)
        if urlh.url.startswith('https://www.withny.fun/login'):
            self.raise_login_required(login_msg)
        return webpage

    def _search_next_seg(self, keyword, webpage, video_id):
        # _search_nextjs_v13_data() does not work properly, manually parse data instead
        return traverse_obj(re.findall(r'<script\b[^>]*>self\.__next_f\.push\((\[.+?\])\)</script>', webpage), (
            lambda _, v: rf'\"{keyword}\"' in v,
            {lambda x: self._parse_json(x, video_id)[1]},
            {lambda x: self._search_json(rf'"{keyword}"\s*:\s*', x, keyword, video_id)}
        ))

    def _parse_archive(self, archive_data, video_id):
        if (record_count := len(archive_data.get('ivsRecords') or [])) != 1:
            self.report_warning(f'Expected single ivsRecords, got {record_count}')
        m3u8_url = traverse_obj(archive_data, ('ivsRecords', 0, 'archiveUrl', {url_or_none}))
        if not m3u8_url:
            raise ExtractorError('Failed to find archive URL')
        for name, value in (archive_data.get('cookies') or {}).items():
            self._set_cookie('.withny.fun', name, value, discard=True)
        return {
            'id': video_id,
            'formats': self._extract_m3u8_formats(m3u8_url, video_id),
            'age_limit': 18,
            'live_status': 'was_live',
            **traverse_obj(archive_data, {
                'title': ('title', {str}),
                'description': ('description', {str}, {clean_html}),
                'thumbnail': ('thumbnailUrl', {url_or_none}),
                'timestamp': ('createdAt', {parse_iso8601}),
                'uploader': ('cast', 'user', 'name'),
                'uploader_id': ('cast', 'user', 'username', {str}),
                'duration': ('ivsRecords', 0, 'recordingDurationMs', {lambda x: int_or_none(x, scale=1000)}),
            }),
        }


class WithnyVideoIE(WithnyBaseIE):
    _VALID_URL = r'https://www.withny.fun/(?:user/)?archives/(?P<id>[\d\w\-]+)'
    _TESTS = [{
        'url': 'https://www.withny.fun/user/archives/463019c0-3c34-494e-a3b3-ea6546ee63ac',
        'info_dict': {
            'id': '463019c0-3c34-494e-a3b3-ea6546ee63ac',
            'ext': 'mp4',
            'title': 'md5:d15ae047797fba83617af139aa0eeca2',
            'description': 'md5:91d282a920eda4dc84184e16a6957f26',
            'uploader': '桜彗ふらち',
            'uploader_id': 'OuseFurachi',
            'duration': 4032,
            'thumbnail': r're:https://.*',
            'timestamp': 1723990247,
            'upload_date': '20240818',
            'age_limit': 18,
            'live_status': 'was_live',
        },
    }]

    def _real_extract(self, url):
        video_id = self._match_id(url)

        webpage = self._download_webpage(f'https://www.withny.fun/user/archives/{video_id}', video_id)
        archive_data = (self._search_next_seg('archiveData', webpage, video_id) or [None])[0]
        if not archive_data:
            raise ExtractorError('Failed to find archive data')
        return self._parse_archive(archive_data, video_id)


class WithnyPurchaseListIE(WithnyBaseIE):
    _VALID_URL = r'https://www.withny.fun/user/(?P<id>archives)/?(?:[?#]|$)'
    _TESTS = [{
        'url': 'https://www.withny.fun/user/archives',
        'info_dict': {
            'id': 'archives',
        },
        'playlist_mincount': 1,
    }]

    def _real_extract(self, url):
        def _entries():
            page_size = 1
            for page in itertools.count(1):
                webpage = self._download_webpage(url, 'archive', query={'page': page})
                archives = (self._search_next_seg('initialArchives', webpage, f'page-{page}') or [None])[0]
                if not archives or not archives.get('data'):
                    break
                for item in traverse_obj(archives, ('data', ..., {
                    'id': ('uuid', {str}),
                    'title': ('title', {str}),
                })):
                    yield self.url_result(f'https://www.withny.fun/user/archives/{item["id"]}', WithnyVideoIE, **item)
                page_size = max(page_size, len(archives.get('data') or []))
                if page * page_size >= (archives.get('count') or 0):
                    break
        return self.playlist_result(_entries(), 'archives')


class WithnyLiveIE(WithnyBaseIE):
    _VALID_URL = r'https://www.withny.fun/channels/(?P<id>[\d\w]+)'
    _TESTS = [{
        'url': 'https://www.withny.fun/channels/nekonametuna',
        'only_matching': True,
    }, {
        'url': 'https://www.withny.fun/channels/mikuru',
        'only_matching': True,
    }]

    def _real_extract(self, url):
        user_id = self._match_id(url)

        webpage = self._download_webpage(url, user_id)
        channel_data = (self._search_next_seg('initialCast', webpage, user_id) or [None])[0]
        channel_id = traverse_obj(channel_data, ('ivsChannel', 'uuid', {str}))
        live_status = traverse_obj(channel_data, ('ivsChannel', 'state', {str}))
        if not channel_id or not live_status:
            raise ExtractorError('Failed to find channel data')
        if live_status != 'live':
            if not self._downloader.params.get('wait_for_video'):
                raise UserNotLive(f'Channel is not live: {live_status}')

        if not self._get_cookies(url).get('__Secure-next-auth.session-token'):
            self.raise_login_required()

        ws = self._request_webpage(Request(
            'wss://www.withny.fun/socket.io/', headers={'Origin': 'https://www.withny.fun'},
            query={'uuid': channel_id, 'passCode': 'undefined', 'EIO': 4, 'transport': 'websocket'}),
            user_id, note='Fetching stream info via WebSocket')
        ws.send('40/channels,{"sessionID":"%s"}' % ''.join(random.choices('0123456789abcdef', k=16)))
        try:
            while True:
                if isinstance(msg := ws.recv(), str):
                    if 'token is invalid' in msg or 'Forbidden' in msg:
                        self.raise_login_required(f'Invalid login info: {msg}')

                    if msg.startswith('42/channels,["stream"'):
                        stream_data = json.loads(msg.split(',', maxsplit=1)[1])[1]
                        break
                    elif msg == '2':
                        ws.send('3')  # heartbeat
                    elif 'changeNumOfStandby' in msg:
                        if self._downloader.params.get('wait_for_video'):
                            self.to_screen(f'{user_id}: channel is on standby')
                        else:
                            raise UserNotLive
                    elif 'streamStart' in msg:
                        return self._real_extract(url)
        finally:
            ws.close()

        stream_id = stream_data['uuid']
        m3u8_url = self._download_json(f'https://www.withny.fun/api/streams/{stream_id}/playback-url', user_id)
        m3u8_headers = {'referer': 'https://www.withny.fun/', 'origin': 'https://www.withny.fun'}

        return {
            'id': stream_id,
            'formats': self._extract_m3u8_formats(m3u8_url, user_id, headers=m3u8_headers),
            'age_limit': 18,
            'live_status': 'is_live',
            'http_headers': m3u8_headers,
            **traverse_obj(stream_data, {
                'title': ('title', {str}),
                'description': ('about', {str}, {clean_html}),
                'timestamp': ('startedAt', {parse_iso8601}),
                'thumbnail': ('thumbnailUrl', {url_or_none}),
            }),
            **traverse_obj(channel_data, {
                'uploader': ('user', 'name', {str}),
                'uploader_id': ('user', 'username', {str}),
            }),
        }
