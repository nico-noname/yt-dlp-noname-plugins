import re
from urllib.parse import unquote, urlencode

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.utils import ExtractorError, parse_count, unified_timestamp


class EroVoiceBaseIE(InfoExtractor):
    _VALID_URL = False

    def _extract_formats(self, endpoint, clip_id, url):
        # The <audio> element has no src; the player builds this HLS URL
        # from the post ID. Segments are AES-128 encrypted, with the key
        # served from keygen.php (named in the playlist itself).
        m3u8_url = (
            'https://erovoice-ch.com/wp-content/themes/erovoice-ch'
            '/libs/%s%sid=%s' % (endpoint, '&' if '?' in endpoint else '?', clip_id))
        # The playlist endpoint returns an empty playlist unless the
        # request looks like a player fetch: a Referer is required, and
        # Sec-Fetch-Mode: navigate (yt-dlp's default) is rejected.
        headers = {'Referer': url, 'Sec-Fetch-Mode': 'cors'}
        formats = self._extract_m3u8_formats(
            m3u8_url, clip_id, 'm4a', m3u8_id='hls', headers=headers)
        for fmt in formats:
            fmt['vcodec'] = 'none'
            # The downloader refetches the playlist, so it needs the
            # same headers as the extraction request above.
            fmt['http_headers'] = headers
            # When ffmpeg does the HLS download (no pycryptodomex), it
            # rejects the .php key URL and the signed segment URLs
            # unless extension checks are lifted.
            fmt['downloader_options'] = {'ffmpeg_args': [
                '-allowed_extensions', 'ALL',
                '-allowed_segment_extensions', 'ALL']}
        return formats

    def _metadata(self, webpage):
        uploader_id, uploader = self._search_regex(
            r'class="authorUser"><a href="https://erovoice-ch\.com/(?P<id>[^"/]+)">(?P<name>[^<]+)</a>',
            webpage, 'uploader', group=('id', 'name'), default=(None, None))
        # Only the tags in the info section; the sidebar also links
        # popular tags that are not this clip's.
        info_section = webpage[
            webpage.find('id="voiceInfos"'):webpage.find('class="tabswrap"')]
        return {
            'title': re.sub(r'\s*\|\s*えろおんちゃんねる\s*$', '',
                            self._og_search_title(webpage) or ''),
            'description': self._og_search_description(webpage),
            'thumbnail': self._og_search_thumbnail(webpage),
            'uploader': uploader,
            'uploader_id': uploader_id,
            'uploader_url': 'https://erovoice-ch.com/%s' % uploader_id if uploader_id else None,
            'timestamp': unified_timestamp(self._search_regex(
                r'class="postTime">(\d{4}/\d{1,2}/\d{1,2})<', webpage,
                'upload date', default=None), tz_offset=9),
            'view_count': parse_count(self._search_regex(
                r'class="postView"[^>]*>([\d,]+)<', webpage, 'view count',
                default=None)),
            'tags': [unquote(t) for t in dict.fromkeys(re.findall(
                r'https://erovoice-ch\.com/tag/([^"/]+)', info_section))],
            'age_limit': 18,
        }

    def _warn_if_follower_only(self, webpage):
        if 'フォロワー限定公開' in webpage:
            self.report_warning(
                'This audio is follower-only; extraction may fail '
                'or be incomplete without login')

    @staticmethod
    def _post_urls(webpage):
        return list(dict.fromkeys(
            'https://erovoice-ch.com/%s/%s.html' % post
            for post in re.findall(
                r'https://erovoice-ch\.com/([a-z0-9-]+)/(\d+)\.html', webpage)))


class EroVoiceIE(EroVoiceBaseIE):
    IE_NAME = 'erovoice'
    _TESTS = [{
        'url': 'https://erovoice-ch.com/ero-voice/9155.html',
        'info_dict': {'id': '9155', 'ext': 'm4a'},
        'params': {'skip_download': True},
    }]
    _VALID_URL = r'https?://(?:www\.)?erovoice-ch\.com/(?P<category>ero-voice|ero-asmr|moe-asmr)/(?P<id>\d+)\.html'

    def _real_extract(self, url):
        clip_id = self._match_id(url)
        webpage = self._download_webpage(url, clip_id)
        self._warn_if_follower_only(webpage)
        return {
            'id': clip_id,
            'formats': self._extract_formats(
                'getm3u8file_origints.php', clip_id, url),
            'categories': [self._match_valid_url(url).group('category')],
            **self._metadata(webpage),
        }


class EroVoiceLiveIE(EroVoiceBaseIE):
    IE_NAME = 'erovoice:live'
    _TESTS = [{
        'url': 'https://erovoice-ch.com/live/littleholylight6ac6c33ec83a64923',
        'info_dict': {'id': '8698', 'ext': 'm4a'},
        'params': {'skip_download': True},
    }]
    _VALID_URL = r'https?://(?:www\.)?erovoice-ch\.com/live/(?P<id>[a-zA-Z0-9_-]+)/?$'

    def _real_extract(self, url):
        slug = self._match_id(url)
        webpage = self._download_webpage(url, slug)
        self._warn_if_follower_only(webpage)
        post_id, live_flag = self._search_regex(
            r'"postid":"(?P<id>\d+)","liveFlag":"(?P<flag>[^"]+)"',
            webpage, 'live info', group=('id', 'flag'))
        endpoint = {
            'archive': 'getm3u8file_archive.php',
            'live': 'getm3u8file_live.php?livestatus=live',
        }.get(live_flag, 'getm3u8file_origints.php')
        return {
            'id': post_id,
            'formats': self._extract_formats(endpoint, post_id, url),
            'is_live': live_flag == 'live',
            **self._metadata(webpage),
        }


class EroVoiceSeriesIE(EroVoiceBaseIE):
    IE_NAME = 'erovoice:series'
    _TESTS = [{
        'url': 'https://erovoice-ch.com/series/6b0a435e225054hls2of57t',
        'playlist_mincount': 1,
    }]
    _VALID_URL = r'https?://(?:www\.)?erovoice-ch\.com/series/(?P<id>[a-zA-Z0-9_-]+)/?$'

    def _real_extract(self, url):
        series_id = self._match_id(url)
        webpage = self._download_webpage(url, series_id)
        title = self._search_regex(
            r'<h1[^>]*>([^<]+)</h1>', webpage, 'series title', default=series_id)
        entries = [self.url_result(u) for u in self._post_urls(webpage)]
        return self.playlist_result(entries, series_id, title)


class EroVoiceUserIE(EroVoiceBaseIE):
    IE_NAME = 'erovoice:user'
    _TESTS = [{
        'url': 'https://erovoice-ch.com/erika_m_voice',
        'playlist_mincount': 1,
    }, {
        'url': 'https://erovoice-ch.com/sgr_restart?author=livelist',
        'playlist_mincount': 1,
    }]
    # Author pages live at the top level, alongside reserved paths.
    _VALID_URL = (
        r'https?://(?:www\.)?erovoice-ch\.com/(?P<id>'
        r'(?!(?:voice|live|series|category|tag|sex|blog|events?|eventinfo|allsearch|commerce|contact|guideline|help|login|privacy-policy|ranking|registration|terms'
        r'|voice-request)(?:/|$))[a-z0-9_-]+)/?'
        r'(?:\?author=(?P<tab>postvoise|livelist))?$')

    def _real_extract(self, url):
        user_id = self._match_id(url)
        tab = self._match_valid_url(url).group('tab') or 'postvoise'
        webpage = self._download_webpage(
            'https://erovoice-ch.com/%s' % user_id, user_id)
        # The profile page carries all of the author's posts in the
        # postvoise tab and their live archives in the livelist tab;
        # the timeline tab repeats the posts with comments.
        # ?author=livelist selects the live archives instead.
        if 'data-cname="postvoise"' not in webpage:
            raise ExtractorError('Not an author page', expected=True)
        if tab == 'livelist':
            section = webpage[
                webpage.find('data-cname="livelist"'):webpage.find('data-cname="timeline"')]
            entries = [self.url_result('https://erovoice-ch.com/live/%s' % slug)
                       for slug in dict.fromkeys(re.findall(
                           r'https://erovoice-ch\.com/live/([a-zA-Z0-9_-]+)', section))]
        else:
            section = webpage[
                webpage.find('data-cname="postvoise"'):webpage.find('data-cname="livelist"')]
            entries = self._author_post_entries(user_id, self._post_urls(section))
        title = self._search_regex(
            r'<h1[^>]*>([^<]+)</h1>', webpage, 'author name', default=user_id)
        if tab == 'livelist':
            return self.playlist_result(
                entries, '%s:livelist' % user_id, '%s ライブ配信' % title)
        return self.playlist_result(entries, user_id, title)

    def _author_post_entries(self, user_id, first_urls):
        # The postvoise tab holds the first 50 posts; the rest are
        # loaded by infinite scroll through admin-ajax.
        seen = set(first_urls)
        yield from (self.url_result(u) for u in first_urls)
        # Advance by the number of posts actually received, not a
        # fixed 50: the first page may hold more, and the ajax
        # response may hold fewer.
        start = len(first_urls)
        while len(first_urls) >= 50:
            response = self._download_json(
                'https://erovoice-ch.com/wp-admin/admin-ajax.php', user_id,
                data=urlencode({
                    'action': 'getSQLDataAuthorPostData',
                    'userName': user_id, 'items': 50, 'start': start,
                    'ajax': 'true'}).encode(),
                headers={'Referer': 'https://erovoice-ch.com/%s' % user_id})
            if not isinstance(response, dict) or not isinstance(
                    response.get('getDatas') or '', str):
                raise ExtractorError(
                    'Unexpected author posts response', video_id=user_id)
            received = self._post_urls(response.get('getDatas') or '')
            if not received:
                break
            urls = [u for u in received if u not in seen]
            seen.update(urls)
            yield from (self.url_result(u) for u in urls)
            if response.get('end'):
                break
            start += len(received)


class EroVoiceLiveListIE(EroVoiceBaseIE):
    IE_NAME = 'erovoice:live:list'
    _TESTS = [{
        'url': 'https://erovoice-ch.com/live',
        'playlist_mincount': 1,
    }]
    _VALID_URL = r'https?://(?:www\.)?erovoice-ch\.com/live(?:/page/\d+)?/?$'

    def _fetch_page(self, page):
        # page is 0-based; the site's /live/page/ is 1-based.
        webpage = self._download_webpage(
            'https://erovoice-ch.com/live/page/%d' % (page + 1), 'live',
            note='Downloading page %d' % (page + 1))
        slugs = [slug for slug in dict.fromkeys(re.findall(
            r'https://erovoice-ch\.com/live/([a-zA-Z0-9_-]+)', webpage))
            if slug != 'page']
        if '/live/page/%d' % (page + 2) not in webpage or not slugs:
            self._end_page = page
        slugs = [slug for slug in slugs if slug not in self._seen]
        self._seen.update(slugs)
        return [self.url_result('https://erovoice-ch.com/live/%s' % slug)
                for slug in slugs]

    def _real_extract(self, url):
        self._seen = set()
        self._end_page = None

        # A plain generator, not OnDemandPagedList: deduping a
        # cross-page duplicate makes a page yield fewer than the
        # fixed page size, which OnDemandPagedList would mistake
        # for the final page and drop the rest.
        def entries():
            page = 0
            while True:
                yield from self._fetch_page(page)
                if self._end_page is not None and page >= self._end_page:
                    break
                page += 1

        return self.playlist_result(entries(), 'live', 'ライブ配信アーカイブ')
