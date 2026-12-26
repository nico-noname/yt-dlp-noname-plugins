import re
from urllib.parse import unquote

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.utils import parse_count, unified_timestamp


class KoeKoeIE(InfoExtractor):
    IE_NAME = 'koekoe'
    _TESTS = [{
        'url': 'https://koe-koe.com/detail.php?n=810107',
        'info_dict': {'id': '810107', 'ext': 'mp3'},
        'params': {'skip_download': True},
    }]
    _VALID_URL = r'https?://(?:www\.)?koe-koe\.com/detail\.php\?n=(?P<id>\d+)'

    def _real_extract(self, url):
        clip_id = self._match_id(url)
        webpage = self._download_webpage(url, clip_id)

        entries = self._parse_html5_media_entries(url, webpage, clip_id)
        entry = entries[0] if entries else {
            'url': 'https://file.koe-koe.com/sound/upload/%s.mp3' % clip_id,
            'ext': 'mp3',
        }

        title = self._og_search_title(webpage)
        title = re.sub(r'\s*\[%s\]\s*-\s*Koe-Koe.*$' % clip_id, '', title or '')

        duration = self._search_regex(
            r'audioTime[^>]*>(?:(\d+)分)?(?:(\d+)秒)?<', webpage, 'duration',
            group=(1, 2), default=(None, None))
        duration = (int(duration[0] or 0) * 60 + int(duration[1] or 0)) or None

        # Recent posts only show a relative time (@13分前); older ones
        # show an absolute date (@19/8/27).
        upload_date = self._search_regex(
            r'metaIcon_up">@(\d{2}/\d{1,2}/\d{1,2})<', webpage, 'upload date',
            default=None)

        # Actual tags live in the tag box; the page also links recommended
        # and popular tags, which are not this clip's tags.
        tag_start = webpage.find('<div id="tag">')
        tag_end = webpage.find('koe_tag.php', tag_start)
        tag_box = webpage[tag_start:tag_end if tag_end >= 0 else None] if tag_start >= 0 else ''
        tag_box = re.sub(
            r'<p><span style="font-weight: bold;">おすすめタグ:.*?</p>', '',
            tag_box, flags=re.S)

        for fmt in entry.get('formats') or [entry]:
            fmt['url'] = re.sub(r'^(?:https?:)?//', 'https://', fmt['url'])
        entry.update({
            'id': clip_id,
            'title': title,
            'description': self._og_search_description(webpage),
            'thumbnail': self._og_search_thumbnail(webpage),
            'vcodec': 'none',
            'duration': duration,
            'uploader': self._search_regex(
                r'class="user_name">([^<]+)<', webpage, 'uploader', default=None),
            'timestamp': unified_timestamp(
                '20' + upload_date if upload_date else None, tz_offset=9),
            'view_count': parse_count(self._search_regex(
                r'再生数\s*:\s*([\d,]+)', webpage, 'view count', default=None)),
            'tags': [unquote(t) for t in dict.fromkeys(
                re.findall(r'tag_list\.php\?tag=([^"&]+)', tag_box))],
            'age_limit': 18,
        })
        return entry


class KoeKoePlaylistIE(InfoExtractor):
    IE_NAME = 'koekoe:playlist'
    _TESTS = [{
        'url': 'https://koe-koe.com/playlist.php?n=77',
        'playlist_mincount': 1,
    }]
    _VALID_URL = r'https?://(?:www\.)?koe-koe\.com/playlist\.php\?n=(?P<id>\d+)'

    def _real_extract(self, url):
        playlist_id = self._match_id(url)
        webpage = self._download_webpage(url, playlist_id)
        title, uploader = self._search_regex(
            r'<title>(?P<title>.*?)\s*\((?P<uploader>.+?)のプレイリスト）'
            r'\s*-\s*Koe-Koe',
            webpage, 'playlist title', group=('title', 'uploader'),
            default=(playlist_id, None))
        entries = [self.url_result(
            'https://koe-koe.com/detail.php?n=%s' % clip_id)
            for clip_id in dict.fromkeys(
                re.findall(r'detail\.php\?n=(\d+)', webpage))]
        return self.playlist_result(entries, playlist_id, title, uploader=uploader)
