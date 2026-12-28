# -*- coding: utf-8 -*-
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software
#  Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston,
#  MA 02110-1301, USA.
#
#  Author: Mauro Soria

from __future__ import annotations

from typing import Any


def default_options() -> dict[str, Any]:
    """Return fresh fallback values for one CLI invocation or test fixture.

    These precede parsed CLI/config input; they are not normalized scan policy.
    Build every mutable container anew, including nested request headers.
    """
    return {
        "urls": [],
        "urls_file": None,
        "stdin_urls": None,
        "cidr": None,
        "raw_file": None,
        "session_file": None,
        "session_id": None,
        "list_sessions": False,
        "sessions_dir": None,
        "config": None,
        "wordlists": [],
        "wordlist_backend": "auto",
        "wordlist_status": False,
        "wordlist_max_size": 500000,
        "extensions": (),
        "force_extensions": False,
        "overwrite_extensions": False,
        "exclude_extensions": (),
        "prefixes": (),
        "suffixes": (),
        "uppercase": False,
        "lowercase": False,
        "capitalization": False,
        "thread_count": 25,
        "recursive": False,
        "deep_recursive": False,
        "force_recursive": False,
        "recursion_depth": 0,
        "recursion_status_codes": set(),
        "filter_threshold": 0,
        "subdirs": [],
        "exclude_subdirs": [],
        "include_status_codes": set(),
        "exclude_status_codes": set(),
        "exclude_sizes": set(),
        "exclude_texts": None,
        "exclude_regex": None,
        "exclude_redirect": None,
        "exclude_response": None,
        "skip_on_status": set(),
        "auto_calibration": False,
        "matcher_mode": "or",
        "filter_mode": "or",
        "match_status_codes": set(),
        "filter_status_codes": set(),
        "match_sizes": (),
        "filter_sizes": (),
        "match_words": (),
        "filter_words": (),
        "match_lines": (),
        "filter_lines": (),
        "match_regex": None,
        "filter_regex": None,
        "match_headers": [],
        "filter_headers": [],
        "match_header_regex": None,
        "filter_header_regex": None,
        "match_time": (),
        "filter_time": (),
        "minimum_response_size": 0,
        "maximum_response_size": 0,
        "max_time": 0,
        "target_max_time": 0,
        "http_method": "GET",
        "request_backend": "python",
        "data": None,
        "data_file": None,
        "nmap_report": None,
        "headers": {},
        "headers_file": None,
        "follow_redirects": False,
        "verify_tls": False,
        "random_agents": False,
        "auth": None,
        "auth_type": None,
        "cert_file": None,
        "key_file": None,
        "user_agent": None,
        "cookie": None,
        "timeout": 10,
        "delay": 0.0,
        "proxies": [],
        "proxies_file": None,
        "proxy_auth": None,
        "replay_proxy": None,
        "tor": None,
        "scheme": None,
        "max_rate": 0,
        "max_retries": 1,
        "network_interface": None,
        "ip": None,
        "exit_on_error": False,
        "crawl": False,
        "find_backup": False,
        "async_mode": True,
        "full_url": False,
        "redirects_history": False,
        "color": True,
        "quiet": False,
        "disable_cli": False,
        "verbose": False,
        "output_file": None,
        "output_table": None,
        "output_formats": None,
        "sqlite_commit_batch_size": 1,
        "mysql_url": None,
        "postgres_url": None,
        "save_response": None,
        "save_response_jsonl": None,
        "log_file": None,
        "log_file_size": 0
    }
