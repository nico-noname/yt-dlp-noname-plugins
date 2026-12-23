import urllib.parse

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.utils import (
    ExtractorError,
    determine_ext,
    int_or_none,
    parse_iso8601,
    str_or_none,
    traverse_obj,
    url_or_none,
)


class OtobananaBaseIE(InfoExtractor):
    _VALID_URL = False
    # The site is a Nuxt app; its frontend talks to this BFF. The backend
    # itself (api.otobanana.com) refuses direct calls ('only for the BFF'),
    # and the old api.v2.otobanana.com host is gone (404).
    _API_BASE = 'https://otobanana.com/api'
    # https://otobanana.com/api/categories (kind == 'voice' only)
    _CATEGORIES = {
        'talk': '雑談',
        'read': '読み聞かせ',
        'asmr': 'ASMR',
        'hobby': '趣味',
        'other': 'その他',
        'for_men': '男性向け',
        'for_women': '女性向け',
        'bl': 'ボーイズラブ',
        'liliy': '百合・ガールズラブ',
        'maniac': 'マニアック',
        'official': '公式',
    }
    # The new API carries no is_adult flag; the adult categories are the
    # ones that used to be served with ?is_adult=true.
    _ADULT_CATEGORIES = {'for_men', 'for_women', 'bl', 'liliy', 'maniac'}

    @staticmethod
    def _quote_id(id_):
        # IDs come from the URL; quote them for API paths so '/' or '..'
        # in an ID cannot traverse to a different endpoint. quote() never
        # encodes '.', so encode all-dot IDs explicitly.
        if set(id_) == {'.'}:
            return '%2E' * len(id_)
        return urllib.parse.quote(id_, safe='')

    def _extract_formats(self, audio_url, fallback_audio_url, cast_id):
        formats = []
        if audio_url:
            formats.extend(self._extract_m3u8_formats(
                audio_url, cast_id, 'mp4', m3u8_id='hls', fatal=False))
        if fallback_audio_url:
            formats.append({
                'url': fallback_audio_url,
                'format_id': 'mp3',
                'ext': determine_ext(fallback_audio_url, 'mp3'),
                'vcodec': 'none',
            })
        return formats

    def _parse_post(self, post):
        # post is a full /api/posts object: a detail response, or one item
        # of a /api/posts list (results).
        voice = traverse_obj(post, ('voice', {dict})) or {}
        vp = traverse_obj(post, ('voicePost', {dict})) or {}
        author = traverse_obj(post, ('author', {dict})) or {}
        category = traverse_obj(voice, ('category', {dict})) or {}
        category_slug = traverse_obj(category, ('slug', {str_or_none}))
        category_name = (
            traverse_obj(category, ('name', {str_or_none}))
            or self._CATEGORIES.get(category_slug))
        author_id = traverse_obj(author, ('id', {str_or_none}))
        cast_id = traverse_obj(post, ('id', {str_or_none}))
        return {
            'id': cast_id,
            'title': traverse_obj(post, ('title', {str_or_none})),
            'description': traverse_obj(post, ('body', {str_or_none})),
            'timestamp': parse_iso8601(
                post.get('publishedAt') or post.get('createdAt')),
            'duration': traverse_obj(voice, ('durationSeconds', {int_or_none})),
            'view_count': traverse_obj(voice, ('playCount', {int_or_none})),
            'like_count': traverse_obj(post, ('likeCount', {int_or_none})),
            'comment_count': traverse_obj(post, ('commentCount', {int_or_none})),
            'categories': [category_name] if category_name else None,
            'category_key': category_slug,  # site-specific
            'thumbnail': url_or_none(
                voice.get('thumbnailUrl') or vp.get('coverImageUrl')
                or author.get('avatarUrl')),
            'availability': (
                'public' if traverse_obj(post, ('visibility', {str_or_none})) == 'public'
                and not post.get('isLocked') else 'subscriber_only'),
            'age_limit': 18 if category_slug in self._ADULT_CATEGORIES else None,
            'uploader': traverse_obj(author, ('name', {str_or_none})),
            'uploader_id': author_id,
            'uploader_url': (
                f'https://otobanana.com/users/{author_id}' if author_id else None),
            # site-specific
            'gift_banana': traverse_obj(post, ('giftTotal', {int_or_none})),
            'author_gender': traverse_obj(vp, ('authorGender', {str_or_none})),
            'formats': self._extract_formats(
                url_or_none(voice.get('audioUrl')),
                url_or_none(voice.get('fallbackAudioUrl')),
                cast_id),
        }


class OtobananaIE(OtobananaBaseIE):
    _VALID_URL = r'https?://otobanana\.com/(?:(?:general|deep)/cast|voiceposts)/(?P<id>[^/?#]+)'

    def _real_extract(self, url):
        cast_id = self._match_valid_url(url).group('id')
        # Locked (followers-only / purchased) posts 404 here without
        # login, as do deleted or nonexistent ones; only that 404 becomes
        # the clean 'unavailable' error, other failures propagate as-is.
        post, handle = self._download_json_handle(
            f'{self._API_BASE}/posts/{self._quote_id(cast_id)}', cast_id,
            expected_status=404)
        if handle.status == 404:
            raise ExtractorError(
                'This post is unavailable. It may be locked, followers-only, '
                'purchased-only, or deleted.', expected=True)
        info = self._parse_post(post)
        if not info.get('formats'):
            raise ExtractorError(
                'No audio is available for this post. It may be locked.',
                expected=True)
        return info


class OtobananaUserCastIE(OtobananaBaseIE):
    _VALID_URL = r'https?://otobanana\.com/(?:users|(?:general|deep)/user)/(?P<id>[^/?#]+)'

    def _entries(self, author_id):
        # The user page's 音声投稿 tab fetches /api/posts with
        # ?author=<id>&postType=voice, NOT /api/voiceposts?authorId=<id>:
        # the latter drops old posts whose HLS audioUrl is empty (they only
        # have the mp3 fallbackAudioUrl), so it returns fewer items.
        # Note the param is 'author', not 'authorId' — /api/posts ignores
        # authorId and returns the global timeline instead.
        cursor = None
        seen_cursors = set()
        seen_ids = set()
        while True:
            query = {'author': author_id, 'postType': 'voice'}
            if cursor:
                query['cursor'] = cursor
            data = self._download_json(
                f'{self._API_BASE}/posts?{urllib.parse.urlencode(query)}',
                author_id, note='Downloading JSON metadata')
            for entry in traverse_obj(data, ('results', {list})) or []:
                entry_id = traverse_obj(entry, ('id', {str_or_none}))
                if not entry_id or entry_id in seen_ids:
                    continue
                seen_ids.add(entry_id)
                info = self._parse_post(entry)
                info.update({
                    'webpage_url': f'https://otobanana.com/voiceposts/{entry_id}',
                    'extractor_key': OtobananaIE.ie_key(),
                    'extractor': OtobananaIE.IE_NAME,
                })
                if not info.get('formats'):
                    # Locked (followers-only / purchased) posts have no
                    # audio at all. Yield a URL result instead of an entry
                    # with no formats, so the playlist still lists it (the
                    # tab shows it too) and downloading it reports the
                    # clean 'unavailable' error from OtobananaIE.
                    yield {
                        '_type': 'url',
                        'id': entry_id,
                        'title': info.get('title'),
                        'url': info['webpage_url'],
                        'ie_key': OtobananaIE.ie_key(),
                        'webpage_url': info['webpage_url'],
                    }
                    continue
                yield info
            cursor = traverse_obj(data, ('next', {str_or_none}))
            # Guard against a cursor cycle looping forever.
            if not cursor or cursor in seen_cursors:
                break
            seen_cursors.add(cursor)

    def _real_extract(self, url):
        user_id = self._match_valid_url(url).group('id')
        user_info = self._download_json(
            f'{self._API_BASE}/users/{self._quote_id(user_id)}', user_id,
            note='Downloading user JSON metadata')
        return self.playlist_result(
            self._entries(user_id),
            playlist_id=user_id,
            playlist_title=traverse_obj(user_info, ('name', {str_or_none})),
            playlist_uploader=traverse_obj(user_info, ('name', {str_or_none})),
            playlist_uploader_id=user_id,
            playlist_uploader_url=f'https://otobanana.com/users/{user_id}',
            thumbnails=[{'url': url_or_none(user_info.get('avatarUrl'))}],
        )
