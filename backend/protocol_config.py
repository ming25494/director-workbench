"""Shared endpoint and authentication handling for provider adapters."""
from __future__ import annotations

import urllib.parse
import urllib.request

from .store import store


def endpoint_url(base: str, path: str) -> str:
    """Accept an absolute endpoint, or a path relative to the configured base."""
    if path.startswith(('https://', 'http://')):
        return path
    base = base.rstrip('/')
    base_parts = urllib.parse.urlsplit(base)
    base_path = base_parts.path.rstrip('/')
    if base_path and (path == base_path or path.startswith(base_path + '/')):
        return urllib.parse.urlunsplit((base_parts.scheme, base_parts.netloc, path, '', ''))
    return base + '/' + path.lstrip('/')


def configured_request(url, *, kind='ai', key='', settings=None, apply_endpoint=True, **kwargs):
    s = store.get_settings() if settings is None else settings
    endpoint = str(s.get(kind + 'EndpointPath') or '').strip() if apply_endpoint else ''
    original = urllib.parse.urlsplit(url)
    if endpoint:
        url = endpoint_url(str(s.get(kind + 'BaseUrl') or urllib.parse.urlunsplit((original.scheme, original.netloc, '', '', ''))), endpoint)
        replacement = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(original.query, keep_blank_values=True))
        query.update(urllib.parse.parse_qsl(replacement.query, keep_blank_values=True))
        url = urllib.parse.urlunsplit(replacement._replace(query=urllib.parse.urlencode(query)))
    headers = dict(kwargs.pop('headers', {}))
    header_field = kind + ('AuthHeader' if kind == 'vid' else 'CustomAuthHeader')
    prefix_field = kind + ('AuthPrefix' if kind == 'vid' else 'CustomAuthPrefix')
    header = str(s.get(header_field) or 'Authorization').strip()
    prefix = str(s.get(prefix_field) if s.get(prefix_field) is not None else 'Bearer ')
    custom = header != 'Authorization' or prefix != 'Bearer '
    if key and custom:
        headers = {k: v for k, v in headers.items() if k.lower() not in ('authorization', 'x-api-key', 'x-goog-api-key', header.lower())}
        parts = urllib.parse.urlsplit(url)
        query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if k != 'key']
        if header == '?key=':
            query.append(('key', key))
        else:
            headers[header] = prefix + key
        url = urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))
    elif key and not any(k.lower() in ('authorization', 'x-api-key', 'x-goog-api-key') for k in headers) and 'key' not in dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)):
        headers['Authorization'] = 'Bearer ' + key
    return urllib.request.Request(url, headers=headers, **kwargs)
