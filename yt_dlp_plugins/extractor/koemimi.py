import re
from urllib.parse import unquote

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.utils import int_or_none, parse_count, unified_timestamp


class KoemimiIE(InfoExtractor):
    IE_NAME = 'koemimi'
    _TESTS = [{
        'url': 'https://koemimi.com/c/e669u79tdg',
        'info_dict': {'id': 'e669u79tdg', 'ext': 'm4a'},
        'params': {'skip_download': True},
    }]
    _VALID_URL = r'https?://(?:www\.)?koemimi\.com/(?:(?:en|ko|zh|zh-hant)/)?c/(?P<id>[a-z0-9]+)'

    def _real_extract(self, url):
        clip_id = self._match_id(url)
        # Fetch the canonical (Japanese) page so metadata parsing does
        # not depend on the locale prefix of the given URL.
        webpage = self._download_webpage('https://koemimi.com/c/%s' % clip_id, clip_id)

        # The <audio> element has no src; the file URL only appears in the
        # embedded player data, alongside the related clips' URLs. The
        # clip's own file is the one whose name starts with its ID.
        audio_url = self._search_regex(
            r'(https://audio\.koemimi\.com/a/%s-[0-9a-f]+\.m4a)' % re.escape(clip_id),
            webpage, 'audio URL')

        uploader_id, uploader = self._search_regex(
            r'href="/u/(?P<id>[a-z0-9]+)">(?P<name>[^<]*)', webpage, 'uploader',
            group=('id', 'name'), default=(None, None))

        return {
            'id': clip_id,
            'title': self._og_search_title(webpage),
            'description': self._og_search_description(webpage),
            'thumbnail': self._og_search_thumbnail(webpage),
            'url': audio_url,
            'ext': 'm4a',
            'vcodec': 'none',
            'duration': int_or_none(self._search_regex(
                r'aria-valuemax="(\d+)"', webpage, 'duration', default=None)),
            'uploader': uploader,
            'uploader_id': uploader_id,
            'uploader_url': 'https://koemimi.com/u/%s' % uploader_id if uploader_id else None,
            'timestamp': unified_timestamp(self._search_regex(
                r'(\d{4}/\d{2}/\d{2} \d{2}:\d{2})', webpage, 'upload date', default=None),
                tz_offset=9),
            'view_count': parse_count(self._search_regex(
                r'data-testid="play-count"[^>]*>([\d,]+)', webpage, 'view count',
                default=None)),
            'like_count': parse_count(self._search_regex(
                r'data-testid="like-count"[^>]*>([\d,]+)', webpage, 'like count',
                default=None)),
            'tags': [unquote(t) for t in dict.fromkeys(
                re.findall(r'href="/\?tag=([^"]+)"', webpage))],
            'categories': [genre] if (genre := self._search_regex(
                r'data-testid="clip-genre"[^>]*>([^<]+)', webpage, 'genre',
                default=None)) else [],
            'age_limit': 18,
        }


class KoemimiUserIE(InfoExtractor):
    IE_NAME = 'koemimi:user'
    _TESTS = [{
        'url': 'https://koemimi.com/u/g7kecpagtxdt',
        'playlist_mincount': 1,
    }]
    _VALID_URL = (
        r'https?://(?:www\.)?koemimi\.com/(?:(?:en|ko|zh|zh-hant)/)?'
        r'u/(?P<id>[a-z0-9]+)(?:\?sort=(?P<sort>[a-z]+))?')

    def _fetch_page(self, page):
        # page is 0-based; the site's ?page= is 1-based.
        query = '?page=%d' % (page + 1)
        if self._sort:
            query += '&sort=%s' % self._sort
        webpage = self._download_webpage(
            'https://koemimi.com/u/%s%s' % (self._user_id, query),
            self._user_id, note='Downloading page %d' % (page + 1),
            # An out-of-range page may 404; that is the end of the
            # list, not an error after yielding everything so far.
            expected_status=404 if page else None)
        if page == 0:
            self._title = re.sub(
                r'\s*の音声(?:\s*\|\s*koemimi)?\s*$', '',
                self._og_search_title(webpage) or self._user_id)
        # A pinned clip is shown above the list and excluded from
        # it, so collect the pinned area plus the clip list itself.
        # Links below the list (related clips etc.) must not count:
        # they can change per page and would keep paging forever.
        list_start = webpage.find('data-testid="clip-list"')
        if list_start < 0:
            # No list (empty/out-of-range page, or markup changed):
            # on the first page fall back to page-wide links, but
            # never page further on that basis.
            self._list_count = 0
            areas = webpage if page == 0 else ''
        else:
            list_end = webpage.find('</ol>', list_start)
            clip_list = webpage[list_start:list_end if list_end >= 0 else None]
            self._list_count = len(dict.fromkeys(
                re.findall(r'href="/c/([a-z0-9]+)"', clip_list)))
            areas = webpage[:list_start] + clip_list
        clip_ids = [clip_id for clip_id in dict.fromkeys(
            re.findall(r'href="/c/([a-z0-9]+)"', areas))
            if clip_id not in self._seen]
        self._seen.update(clip_ids)
        return [self.url_result('https://koemimi.com/c/%s' % clip_id)
                for clip_id in clip_ids]

    def _real_extract(self, url):
        self._user_id = self._match_id(url)
        self._sort = self._match_valid_url(url).group('sort')
        self._seen = set()
        self._title = self._user_id
        # Fetch the first page now so the playlist gets its title;
        # further pages are fetched on demand. A plain generator is
        # used instead of OnDemandPagedList because the first page
        # may hold 21 clips (20 listed plus the pinned one), which
        # would break its fixed page-size indexing.
        first_page = self._fetch_page(0)

        def entries():
            yield from first_page
            # Page on while the clip list itself is full (20); the
            # pinned clip does not count towards it.
            page = 1
            while self._list_count >= 20:
                yield from self._fetch_page(page)
                page += 1

        return self.playlist_result(entries(), self._user_id, self._title)
