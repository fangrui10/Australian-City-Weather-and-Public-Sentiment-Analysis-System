"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Set, Tuple

import requests
from flask import current_app


SUBREDDITS = [
    "melbourne",
    "sydney",
    "brisbane",
    "perth",
    "adelaide",
    "canberra",
    "hobart",
    "darwin",
]

START_DATE = "2025-03-01"

HISTORY_BASE_URL = "https://arctic-shift.photon-reddit.com/api/posts/search"
USER_AGENT = "macOS:comp90024_team_55:0.1 (by /u/replace_with_team_account)"
REQUEST_TIMEOUT_SECONDS = 30.0
HISTORY_MAX_RETRIES = 5
RETRY_BACKOFF_SECONDS = 2.0
SLEEP_SECONDS = 0.2
PAGE_SIZE = None
MAX_PAGES_PER_SUBREDDIT = 0

SKIP_AUTOMODERATOR = True

ENQUEUE_URL = "http://router.fission/enqueue/reddit_raw"
SKIP_ENQUEUE = False
LOCAL_OUTPUT_PATH = ""

INCREMENTAL_OVERLAP_SECONDS = 3600

ES_URL = "https://elasticsearch-es-http.elastic.svc.cluster.local:9200"
ES_INDEX = "reddit_data"
ES_REQUEST_TIMEOUT_SECONDS = 10.0
ES_USERNAME_PATH = "/configs/default/shared-data/ES_USERNAME"
ES_PASSWORD_PATH = "/configs/default/shared-data/ES_PASSWORD"


def _log(level: str, message: str) -> None:
    try:
        getattr(current_app.logger, level)(message)
    except RuntimeError:
        print(message)


def _read_es_auth() -> Tuple[str, str]:
    def _read(path: str, default: str) -> str:
        try:
            return Path(path).read_text(encoding="utf-8").strip() or default
        except OSError:
            return default

    return _read(ES_USERNAME_PATH, "elastic"), _read(ES_PASSWORD_PATH, "elastic")


def _iso_from_epoch(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _created_at_iso(epoch: Optional[int]) -> Optional[str]:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def _created_utc(submission: Dict[str, object]) -> Optional[int]:
    raw = submission.get("created_utc", submission.get("created"))
    if raw is None:
        return None
    return int(float(raw))


def _content_text(submission: Dict[str, object]) -> str:
    parts = [
        str(submission.get("title") or "").strip(),
        str(submission.get("selftext") or "").strip(),
    ]
    return "\n\n".join(p for p in parts if p)


def _permalink_url(submission: Dict[str, object]) -> str:
    permalink = str(submission.get("permalink") or "")
    if not permalink:
        return ""
    if permalink.startswith(("http://", "https://")):
        return permalink
    return f"https://www.reddit.com{permalink}"


def _normalize_submission(subreddit: str, submission: Dict[str, object]) -> Dict[str, object]:
    submission_id = str(submission.get("id") or "")
    fullname = str(submission.get("name") or f"t3_{submission_id}")
    created_utc = _created_utc(submission)
    return {
        "id": fullname,
        "source": "reddit",
        "provider": "arctic_shift",
        "kind": "submission",
        "platform_id": submission_id,
        "subreddit": subreddit,
        "subreddit_name_prefixed": str(
            submission.get("subreddit_name_prefixed") or f"r/{subreddit}"
        ),
        "author": str(submission.get("author") or ""),
        "title": str(submission.get("title") or ""),
        "body": str(submission.get("selftext") or ""),
        "text": _content_text(submission),
        "created_at": _created_at_iso(created_utc),
        "ingested_at": _iso_utc_now(),
        "permalink": _permalink_url(submission),
        "url": str(submission.get("url") or ""),
        "score": int(submission.get("score") or 0),
        "upvote_ratio": submission.get("upvote_ratio"),
        "num_comments": int(submission.get("num_comments") or 0),
        "is_self": bool(submission.get("is_self")),
        "over_18": bool(submission.get("over_18")),
        "link_flair_text": str(submission.get("link_flair_text") or ""),
        "domain": str(submission.get("domain") or ""),
    }


def _build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"Accept": "application/json", "User-Agent": USER_AGENT})
    return session


def _latest_indexed_epoch(auth: Tuple[str, str], subreddit: str) -> Optional[int]:
    response = requests.post(
        f"{ES_URL}/{ES_INDEX}/_search",
        json={
            "size": 1,
            "_source": ["created_at"],
            "query": {"term": {"city.keyword": subreddit}},
            "sort": [{"created_at": {"order": "desc"}}],
        },
        verify=False,
        auth=auth,
        timeout=ES_REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()

    hits = response.json().get("hits", {}).get("hits", [])
    if not hits:
        return None

    latest = hits[0].get("_source", {}).get("created_at")
    if latest is None:
        return None
    if isinstance(latest, (int, float)):
        return int(float(latest))

    iso = str(latest)
    if iso.endswith("Z"):
        iso = iso[:-1] + "+00:00"
    return int(datetime.fromisoformat(iso).timestamp())


def _resolve_start_epoch(auth: Tuple[str, str], subreddit: str) -> Tuple[int, Optional[int]]:
    default_start = int(
        datetime.strptime(START_DATE, "%Y-%m-%d")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )
    try:
        latest = _latest_indexed_epoch(auth, subreddit)
    except Exception as exc:
        _log(
            "warning",
            f"Falling back to START_DATE for r/{subreddit} after checkpoint lookup failed: {exc}",
        )
        return default_start, None

    if latest is None:
        return default_start, None

    start = max(default_start, latest - INCREMENTAL_OVERLAP_SECONDS)
    return start, latest


def _fetch_page(
    session: requests.Session,
    subreddit: str,
    after_epoch: int,
    end_epoch: int,
) -> List[Dict[str, object]]:
    params = {
        "subreddit": subreddit,
        "after": _iso_from_epoch(after_epoch),
        "before": _iso_from_epoch(end_epoch),
        "limit": PAGE_SIZE if PAGE_SIZE is not None else "auto",
        "sort": "asc",
        "sort_type": "created_utc",
    }

    last_error: Optional[Exception] = None
    for attempt in range(1, HISTORY_MAX_RETRIES + 1):
        try:
            response = session.get(
                HISTORY_BASE_URL, params=params, timeout=REQUEST_TIMEOUT_SECONDS
            )
            response.raise_for_status()
            data = response.json().get("data", [])
            return data if isinstance(data, list) else []
        except requests.exceptions.RequestException as exc:
            last_error = exc
            if attempt >= HISTORY_MAX_RETRIES:
                break
            _log(
                "warning",
                f"Retrying history fetch for r/{subreddit} on attempt "
                f"{attempt}/{HISTORY_MAX_RETRIES}: {exc}",
            )
            time.sleep(RETRY_BACKOFF_SECONDS * attempt)

    assert last_error is not None
    raise last_error


def _enqueue_payload(records: List[Dict[str, object]]) -> str:
    response = requests.post(ENQUEUE_URL, json=records, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.text


def _write_local_output(records: List[Dict[str, object]], output_path: str) -> Path:
    path = Path(output_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _iter_subreddit_batches(
    session: requests.Session,
    subreddit: str,
    start_epoch: int,
    end_epoch: int,
) -> Iterator[List[Dict[str, object]]]:
    after_epoch = start_epoch
    pages = 0
    yielded_batches = 0
    yielded_records = 0
    seen_ids: Set[str] = set()

    while after_epoch < end_epoch:
        page = _fetch_page(session, subreddit, after_epoch, end_epoch)
        if not page:
            break

        normalized_batch: List[Dict[str, object]] = []
        oldest_in_page: Optional[int] = None
        newest_in_page: Optional[int] = None

        for submission in page:
            if not isinstance(submission, dict):
                continue
            created = _created_utc(submission)
            if created is None or created > end_epoch:
                continue

            oldest_in_page = (
                created if oldest_in_page is None else min(oldest_in_page, created)
            )
            newest_in_page = (
                created if newest_in_page is None else max(newest_in_page, created)
            )

            author = str(submission.get("author") or "")
            if SKIP_AUTOMODERATOR and author.casefold() == "automoderator":
                continue

            normalized = _normalize_submission(subreddit, submission)
            if normalized["id"] in seen_ids:
                continue
            normalized_batch.append(normalized)
            seen_ids.add(str(normalized["id"]))

        if normalized_batch:
            yielded_batches += 1
            yielded_records += len(normalized_batch)
            _log(
                "info",
                f"Prepared batch {yielded_batches} for r/{subreddit} with "
                f"{len(normalized_batch)} records; cumulative={yielded_records}",
            )
            yield normalized_batch

        if newest_in_page is None:
            break

        if oldest_in_page == newest_in_page:
            next_after = newest_in_page + 1
        else:
            next_after = newest_in_page

        if next_after <= after_epoch:
            break
        after_epoch = next_after
        pages += 1

        if MAX_PAGES_PER_SUBREDDIT > 0 and pages >= MAX_PAGES_PER_SUBREDDIT:
            break
        if SLEEP_SECONDS > 0:
            time.sleep(SLEEP_SECONDS)

    _log(
        "info",
        f"Collected {yielded_records} Reddit submissions from r/{subreddit} "
        f"across {yielded_batches} batches",
    )


def main() -> str:
    session = _build_session()
    auth = _read_es_auth()
    end_epoch = int(datetime.now(timezone.utc).timestamp())

    all_records: List[Dict[str, object]] = []
    total_records = 0
    total_batches = 0


    run_started_at = datetime.now(timezone.utc)
    total_subreddits = len(SUBREDDITS)
    _log(
        "info",
        f"=== Reddit harvester RUN START at {run_started_at.isoformat()} "
        f"| subreddits={total_subreddits} | list={SUBREDDITS} "
        f"| end_epoch={end_epoch} ===",
    )


    for idx, subreddit in enumerate(SUBREDDITS, start=1):
        _log(
            "info",
            f"--- Now crawling [{idx}/{total_subreddits}] r/{subreddit} ---",
        )

        start_epoch, latest_indexed = _resolve_start_epoch(auth, subreddit)
        _log(
            "info",
            f"Starting Reddit backfill for r/{subreddit} "
            f"(start_epoch={start_epoch}, end_epoch={end_epoch}, "
            f"latest_indexed_created_at_epoch={latest_indexed})",
        )

        try:
            for batch in _iter_subreddit_batches(session, subreddit, start_epoch, end_epoch):
                total_records += len(batch)
                total_batches += 1
                if LOCAL_OUTPUT_PATH:
                    all_records.extend(batch)
                if SKIP_ENQUEUE:
                    continue
                response = _enqueue_payload(batch)
                _log(
                    "info",
                    f"Enqueued batch of {len(batch)} Reddit records from "
                    f"r/{subreddit} to reddit_raw; enqueue_response={response}",
                )
        except Exception as exc:
            _log(
                "error",
                f"Skipping r/{subreddit} after repeated history fetch failures: {exc}",
            )
            continue

    run_finished_at = datetime.now(timezone.utc)
    run_elapsed_seconds = (run_finished_at - run_started_at).total_seconds()
    run_summary = (
        f"=== Reddit harvester RUN END at {run_finished_at.isoformat()} "
        f"| elapsed={run_elapsed_seconds:.1f}s "
        f"| total_records={total_records} | total_batches={total_batches} ==="
    )

    if total_records == 0:
        message = "No Reddit submissions were collected for the configured backfill window."
        _log("warning", message)
        _log("info", run_summary)
        return message

    local_output_message = ""
    if LOCAL_OUTPUT_PATH:
        local_output_file = _write_local_output(all_records, LOCAL_OUTPUT_PATH)
        local_output_message = f" Saved local copy to {local_output_file}."
        _log("info", f"Wrote {len(all_records)} Reddit records to {local_output_file}")

    if SKIP_ENQUEUE:
        message = (
            f"Collected {total_records} Reddit records locally across "
            f"{total_batches} batches.{local_output_message} Enqueue skipped."
        )
        _log("info", message)
        _log("info", run_summary)
        return message

    message = (
        f"Collected and enqueued {total_records} Reddit records across "
        f"{total_batches} batches."
    )
    _log("info", message)
    _log("info", run_summary)
    return message


if __name__ == "__main__":
    main()
