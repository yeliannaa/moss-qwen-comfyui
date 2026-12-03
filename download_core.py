#!/usr/bin/env python3
"""Optional core weights downloader. No execution without explicit license acknowledgement."""
import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from preflight import safe_model_path

CHUNK = 1024 * 1024
OFFICIAL_REPOS = {'/Comfy-Org/MOSS-Image/resolve/main/',
                  '/Comfy-Org/Qwen-Image-2.1/resolve/main/'}
REDIRECT_HOSTS = {'huggingface.co', 'cdn-lfs.huggingface.co', 'cas-bridge.xethub.hf.co',
                  'cdn-lfs-us-1.hf.co', 'cdn-lfs.hf.co'}


def valid_initial_url(url, entry):
    p = urllib.parse.urlsplit(url)
    return (p.scheme == 'https' and p.netloc == 'huggingface.co' and not p.query and not p.fragment
            and any(p.path == prefix + entry['target_subdir'] + '/' + entry['filename']
                    for prefix in OFFICIAL_REPOS))


class TrustedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urllib.parse.urlsplit(newurl)
        if p.scheme != 'https' or p.hostname not in REDIRECT_HOSTS or p.username or p.password or p.port not in (None, 443):
            raise ValueError('重定向目标不在官方域名白名单')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(CHUNK), b''):
            digest.update(block)
    return digest.hexdigest()


def download_one(root, entry, opener=None):
    url = entry.get('download_url')
    expected = entry.get('official_source_sha256', '')
    if (entry.get('requirement') != 'core' or not url or not valid_initial_url(url, entry)
            or not re.fullmatch('[0-9a-f]{64}', expected)):
        return 'SKIP_UNVERIFIED'
    root = Path(root).resolve()
    destination = safe_model_path(root, entry)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.parent.resolve().parent != root:
        return 'UNSAFE_PATH'
    part = destination.with_name(destination.name + '.part')
    if destination.exists():
        return 'EXISTS_NOT_OVERWRITTEN'
    if part.is_symlink():
        return 'UNSAFE_PATH'
    size = part.stat().st_size if part.exists() else 0
    expected_size = entry['local_size_bytes']
    if size > expected_size:
        return 'PART_TOO_LARGE_KEPT'
    if size < expected_size:
        req = urllib.request.Request(url, headers={'Range': 'bytes={}-'.format(size)} if size else {})
        opener = opener or urllib.request.build_opener(TrustedRedirect())
        with opener.open(req, timeout=60) as response:
            status = response.getcode()
            if size:
                content_range = response.headers.get('Content-Range', '')
                match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', content_range)
                if status != 206 or not match or int(match.group(1)) != size or int(match.group(3)) != expected_size:
                    return 'RESUME_NOT_SUPPORTED_PART_KEPT'
            elif status != 200:
                return 'UNEXPECTED_STATUS'
            with part.open('ab' if part.exists() else 'xb') as stream:
                while True:
                    block = response.read(CHUNK)
                    if not block:
                        break
                    stream.write(block)
                    if stream.tell() > expected_size:
                        return 'PART_TOO_LARGE_KEPT'
    if part.stat().st_size != expected_size:
        return 'INCOMPLETE_PART_KEPT'
    if sha256_file(part) != expected:
        return 'SHA_MISMATCH_PART_KEPT'
    try:
        # Windows rename fails when destination exists; on POSIX use a hard link
        # rather than rename, which would overwrite an existing destination.
        if os.name == 'nt':
            os.rename(part, destination)
        else:
            os.link(part, destination)
    except FileExistsError:
        return 'EXISTS_NOT_OVERWRITTEN'
    except OSError:
        return 'FINALIZE_FAILED_PART_KEPT'
    if os.name != 'nt':
        part.unlink()
    return 'DOWNLOADED_SHA_VERIFIED'


def main(argv=None):
    p = argparse.ArgumentParser(description='可选下载已验证官方来源的六个核心权重')
    p.add_argument('--models-dir', required=True)
    p.add_argument('--accept-licenses', action='store_true', help='确认已分别阅读各模型许可且使用方式符合条件')
    args = p.parse_args(argv)
    manifest = json.loads(Path(__file__).with_name('model_manifest.json').read_text(encoding='utf-8'))
    if not args.accept_licenses:
        print('请先分别阅读模型卡及许可证并确认使用条件，再显式指定 --accept-licenses；本次没有联网或写入。')
        return 2
    failed = False
    for entry in manifest['models']:
        if entry['requirement'] != 'core':
            print('NOT_DOWNLOADED [{}] {}'.format(entry['requirement'], entry['filename']))
            continue
        try:
            result = download_one(args.models_dir, entry)
        except (OSError, ValueError, urllib.error.URLError) as exc:
            # Do not print exception text: redirect URLs may contain temporary credentials.
            result = 'FAILED_PART_KEPT ({})'.format(type(exc).__name__)
        print('{} {}'.format(result, entry['filename']), flush=True)
        if result != 'DOWNLOADED_SHA_VERIFIED':
            # An existing file is deliberately not read or overwritten; user verifies separately.
            failed = True
    print('LoRA 未下载；全部槽位是否可用需另按清单核实。已有文件不会覆盖，亦未自动校验。')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
